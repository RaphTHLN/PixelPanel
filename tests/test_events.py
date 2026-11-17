"""Tests pour l'émission d'événements structurés (panel.events)."""

import json
import pytest

from panel.events import EVENT_PREFIX, emit


def test_emit_format_and_prefix(capsys: pytest.CaptureFixture[str]) -> None:
    """emit écrit une ligne préfixée par @@EVENT et contenant du JSON valide."""
    emit("status", state="connected")
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1
    line = lines[0]
    assert line.startswith(EVENT_PREFIX)

    payload_str = line[len(EVENT_PREFIX) :]
    payload = json.loads(payload_str)
    assert payload == {"event": "status", "state": "connected"}


def test_emit_show_event(capsys: pytest.CaptureFixture[str]) -> None:
    """Événement show avec données de scène et valeur."""
    emit("show", scene="members", value="1 234")
    captured = capsys.readouterr()
    payload = json.loads(captured.out.strip()[len(EVENT_PREFIX) :])
    assert payload == {"event": "show", "scene": "members", "value": "1 234"}


def test_emit_counts_event(capsys: pytest.CaptureFixture[str]) -> None:
    """Événement counts avec les compteurs Discord et TikTok."""
    emit("counts", members="10 500", online="1 200", tiktok="45 000")
    captured = capsys.readouterr()
    payload = json.loads(captured.out.strip()[len(EVENT_PREFIX) :])
    assert payload["event"] == "counts"
    assert payload["members"] == "10 500"
    assert payload["online"] == "1 200"
    assert payload["tiktok"] == "45 000"


def test_emit_action_done_event(capsys: pytest.CaptureFixture[str]) -> None:
    """Événement action_done."""
    emit("action_done", action="power_on")
    captured = capsys.readouterr()
    payload = json.loads(captured.out.strip()[len(EVENT_PREFIX) :])
    assert payload == {"event": "action_done", "action": "power_on"}


def test_emit_multiple_lines(capsys: pytest.CaptureFixture[str]) -> None:
    """Plusieurs événements consécutifs génèrent chacun une ligne séparée."""
    emit("status", state="connecting")
    emit("status", state="connected")
    captured = capsys.readouterr()
    lines = [line for line in captured.out.splitlines() if line]
    assert len(lines) == 2
    assert lines[0].startswith(EVENT_PREFIX)
    assert lines[1].startswith(EVENT_PREFIX)
