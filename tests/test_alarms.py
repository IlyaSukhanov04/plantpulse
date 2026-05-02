import pytest

from plantpulse.alarms import (
    AlarmConfig,
    AlarmEngine,
    AlarmError,
    AlarmKind,
    AlarmState,
    Priority,
    UnknownAlarm,
)
from plantpulse.alarms.defaults import default_alarms
from plantpulse.tags import TagDatabase

LEVEL = "TANK_01_LEVEL"
HI = f"{LEVEL}.HI"


class Harness:
    def __init__(self, *configs: AlarmConfig) -> None:
        self.tags = TagDatabase()
        for name in (LEVEL, "ESD_INTERLOCK"):
            self.tags.update(name, 0, 0)
        self.events = []
        self.engine = AlarmEngine(configs, self.events.append)
        self.now = 0.0

    def feed(self, value: float, seconds: float = 1.0, tag: str = LEVEL) -> AlarmState:
        self.now += seconds
        self.tags.update(tag, value, self.now)
        self.engine.evaluate(self.tags, self.now)
        return self.state

    @property
    def state(self) -> AlarmState:
        return self.engine.status(self.engine.configs[0].id).state


def high(setpoint=80.0, **kwargs) -> AlarmConfig:
    return AlarmConfig(LEVEL, AlarmKind.HI, setpoint, Priority.HIGH, "level high", **kwargs)


# -- state machine ------------------------------------------------------------


def test_acknowledged_alarm_returns_to_normal_on_its_own():
    h = Harness(high())
    assert h.feed(79) is AlarmState.NORMAL
    assert h.feed(80) is AlarmState.UNACK_ACTIVE
    assert h.engine.acknowledge(HI, "OP1", h.now, "on it") is AlarmState.ACK_ACTIVE
    assert h.feed(79) is AlarmState.NORMAL
    assert [e.event for e in h.events] == ["ACTIVE", "ACK", "CLEARED"]
    assert (h.events[1].operator, h.events[1].note) == ("OP1", "on it")


def test_unacknowledged_alarm_stays_listed_after_it_clears():
    h = Harness(high())
    h.feed(85)
    assert h.feed(50) is AlarmState.UNACK_CLEARED
    assert h.engine.annunciated() == [HI]
    assert h.engine.acknowledge(HI, "OP1", h.now) is AlarmState.NORMAL
    assert h.engine.annunciated() == []


def test_cleared_alarm_can_reactivate_before_it_is_acknowledged():
    h = Harness(high())
    h.feed(85)
    h.feed(50)
    assert h.feed(85) is AlarmState.UNACK_ACTIVE


def test_new_occurrence_forgets_the_previous_acknowledgment():
    h = Harness(high())
    h.feed(85)
    h.engine.acknowledge(HI, "OP1", h.now, "first")
    h.feed(50)
    h.feed(85)
    status = h.engine.status(HI)
    assert status.state is AlarmState.UNACK_ACTIVE
    assert status.acked_by is None and status.ack_note is None


def test_nothing_to_acknowledge():
    h = Harness(high())
    with pytest.raises(AlarmError, match="nothing to acknowledge"):
        h.engine.acknowledge(HI, "OP1", 0)
    h.feed(85)
    h.engine.acknowledge(HI, "OP1", h.now)
    with pytest.raises(AlarmError):
        h.engine.acknowledge(HI, "OP1", h.now)


def test_unknown_alarm():
    with pytest.raises(UnknownAlarm):
        Harness(high()).engine.acknowledge("NOPE.HI", "OP1", 0)


# -- deadband and delay -------------------------------------------------------


def test_deadband_prevents_chatter():
    h = Harness(high(deadband=2))
    for value in (80.1, 79.5, 80.2, 78.1, 80.0):
        h.feed(value)
    assert [e.event for e in h.events] == ["ACTIVE"]
    assert h.feed(78.0) is AlarmState.UNACK_CLEARED


def test_deadband_works_upwards_for_low_alarms():
    config = AlarmConfig(LEVEL, AlarmKind.LO, 20, Priority.HIGH, "level low", deadband=2)
    h = Harness(config)
    assert h.feed(20.5) is AlarmState.NORMAL
    assert h.feed(20) is AlarmState.UNACK_ACTIVE
    assert h.feed(21.9) is AlarmState.UNACK_ACTIVE
    assert h.feed(22) is AlarmState.UNACK_CLEARED


def test_on_delay_needs_continuous_violation():
    h = Harness(high(on_delay=3))
    h.feed(85)
    h.feed(85, 2)
    h.feed(70)  # resets the timer
    assert h.feed(85, 5) is AlarmState.NORMAL
    assert h.feed(85, 2.9) is AlarmState.NORMAL
    assert h.feed(85, 0.2) is AlarmState.UNACK_ACTIVE


def test_bad_quality_holds_the_last_state():
    h = Harness(high())
    h.feed(85)
    h.tags = TagDatabase()  # never scanned, so every tag is BAD
    h.engine.evaluate(h.tags, h.now + 1)
    assert h.state is AlarmState.UNACK_ACTIVE


# -- suppression and shelving -------------------------------------------------


def test_suppressed_by_design_while_the_esd_is_tripped():
    config = AlarmConfig(
        LEVEL, AlarmKind.LO, 20, Priority.LOW, "low", suppress_when="ESD_INTERLOCK"
    )
    h = Harness(config)
    h.tags.update("ESD_INTERLOCK", 1, 0)
    assert h.feed(5) is AlarmState.NORMAL
    assert h.engine.status(config.id).suppressed
    h.tags.update("ESD_INTERLOCK", 0, 0)
    assert h.feed(5) is AlarmState.UNACK_ACTIVE


def test_shelved_alarm_leaves_the_list_and_returns_if_still_standing():
    h = Harness(high())
    h.feed(85)
    h.engine.shelve(HI, 60, "OP1", "transmitter being calibrated", h.now)
    assert h.feed(85, 59) is AlarmState.NORMAL
    assert h.engine.annunciated() == []
    assert h.feed(85, 1) is AlarmState.UNACK_ACTIVE
    assert not h.engine.status(HI).shelved
    assert [e.event for e in h.events] == ["ACTIVE", "SHELVED", "UNSHELVED", "ACTIVE"]


def test_unshelving_a_healthy_alarm_stays_quiet():
    h = Harness(high())
    h.engine.shelve(HI, 60, "OP1", "maintenance", h.now)
    h.feed(85)
    h.feed(50)
    h.engine.unshelve(HI, "OP2", h.now)
    assert h.feed(50) is AlarmState.NORMAL


@pytest.mark.parametrize("duration, reason", [(0, "x"), (9 * 3600, "x"), (60, "  ")])
def test_shelving_is_limited_and_needs_a_reason(duration, reason):
    with pytest.raises(AlarmError):
        Harness(high()).engine.shelve(HI, duration, "OP1", reason, 0)


def test_cannot_unshelve_what_is_not_shelved():
    with pytest.raises(AlarmError, match="not shelved"):
        Harness(high()).engine.unshelve(HI, "OP1", 0)


# -- ordering and configuration -----------------------------------------------


def test_list_puts_unacknowledged_then_priority_first():
    hihi = AlarmConfig(LEVEL, AlarmKind.HIHI, 90, Priority.CRITICAL, "level high-high")
    h = Harness(high(), hihi)
    h.feed(95)
    assert h.engine.annunciated() == [hihi.id, HI]
    h.engine.acknowledge(hihi.id, "OP1", h.now)
    assert h.engine.annunciated() == [HI, hihi.id]
    assert h.engine.acknowledge_all("OP1", h.now) == [HI]


def test_configure_reports_only_real_changes():
    engine = Harness(high(deadband=2)).engine
    changes = engine.configure(HI, setpoint=75, deadband=2, priority=Priority.LOW)
    assert changes == {"setpoint": [80, 75], "priority": [Priority.HIGH, Priority.LOW]}
    assert engine.config(HI).setpoint == 75


def test_limits_cannot_cross():
    hihi = AlarmConfig(LEVEL, AlarmKind.HIHI, 90, Priority.CRITICAL, "level high-high")
    engine = Harness(high(), hihi).engine
    with pytest.raises(AlarmError, match="below HIHI"):
        engine.configure(HI, setpoint=90)
    with pytest.raises(AlarmError, match="above HI"):
        engine.configure(hihi.id, setpoint=70)
    assert engine.config(HI).setpoint == 80


def test_disabling_an_active_alarm_clears_it():
    h = Harness(high())
    h.feed(85)
    h.engine.configure(HI, enabled=False)
    assert h.feed(85) is AlarmState.UNACK_CLEARED


def test_default_alarms_are_consistent():
    tags, configs = TagDatabase(), default_alarms()
    order = [AlarmKind.LOLO, AlarmKind.LO, AlarmKind.HI, AlarmKind.HIHI]
    by_tag = {}
    for config in configs:
        definition = tags.definition(config.tag)
        assert definition.lo <= config.setpoint <= definition.hi
        assert config.response, f"{config.id} tells the operator nothing to do"
        if config.kind in order:
            by_tag.setdefault(config.tag, {})[config.kind] = config.setpoint
    for limits in by_tag.values():
        values = [limits[kind] for kind in order if kind in limits]
        assert values == sorted(values)
