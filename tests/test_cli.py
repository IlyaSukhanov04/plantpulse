from __future__ import annotations

import pytest

from plantpulse.cli import settings_from_args


def test_defaults_bind_to_localhost_with_bridges_off(monkeypatch):
    monkeypatch.delenv("PLANTPULSE_MQTT_HOST", raising=False)
    monkeypatch.delenv("PLANTPULSE_MODBUS_PORT", raising=False)
    args = settings_from_args([])
    assert (args.host, args.port) == ("127.0.0.1", 8000)
    assert args.settings.mqtt_host is None
    assert args.settings.modbus_port is None


def test_environment_is_used_when_no_option_is_given(monkeypatch):
    monkeypatch.setenv("PLANTPULSE_MODBUS_PORT", "5020")
    assert settings_from_args([]).settings.modbus_port == 5020


def test_option_wins_over_environment(monkeypatch):
    monkeypatch.setenv("PLANTPULSE_DB_PATH", "from-env.db")
    args = settings_from_args(["--db", "from-option.db", "--seed", "7", "--backfill", "0"])
    assert args.settings.db_path == "from-option.db"
    assert args.settings.seed == 7
    assert args.settings.backfill_s == 0


def test_bad_number_exits_with_usage_error(capsys):
    with pytest.raises(SystemExit) as stop:
        settings_from_args(["--port", "http"])
    assert stop.value.code == 2
    assert "invalid int value" in capsys.readouterr().err
