import pytest

from plantpulse.tags import CATALOGUE, Quality, TagDatabase, TagDef, TagKind, UnknownTag


def test_catalogue_has_the_core_station_tags():
    names = {d.name for d in CATALOGUE}
    assert {
        "TANK_01_LEVEL",
        "PUMP_A_RPM",
        "PUMP_A_CURRENT",
        "LINE_PRESSURE_KPA",
        "FLOW_RATE_LPM",
        "VALVE_INLET_POS",
        "MOTOR_TEMP_C",
        "ESD_INTERLOCK",
    } <= names


def test_only_setpoints_commands_and_modes_are_writable():
    for definition in CATALOGUE:
        expected = definition.kind in (TagKind.SP, TagKind.CMD, TagKind.MODE)
        assert definition.writable is expected


def test_tags_are_bad_until_first_scan():
    tags = TagDatabase()
    assert tags.read("TANK_01_LEVEL").quality is Quality.BAD
    tags.update("TANK_01_LEVEL", 42, ts=1.0)
    assert tags.read("TANK_01_LEVEL").quality is Quality.GOOD


@pytest.mark.parametrize("raw, stored", [(120.0, 100.0), (-3.0, 0.0)])
def test_out_of_range_pv_is_clamped_and_uncertain(raw, stored):
    tags = TagDatabase()
    sample = tags.update("TANK_01_LEVEL", raw, ts=1.0)
    assert sample.value == stored
    assert sample.quality is Quality.UNCERTAIN


def test_unknown_tag():
    with pytest.raises(UnknownTag, match="unknown tag: NOPE"):
        TagDatabase().read("NOPE")


def test_duplicate_definitions_are_rejected():
    definition = TagDef("X", "", "", 0, 1, 0.1)
    with pytest.raises(ValueError, match="duplicate"):
        TagDatabase([definition, definition])
