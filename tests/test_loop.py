"""Tests pour le module panel.loop."""

import pytest

from panel.config import (
    CLOCK_DURATION,
    COUNTER_DURATION,
    REFRESH_INTERVAL,
)
from panel.loop import build_pipeline


def test_build_pipeline_clock() -> None:
    """Mode clock : 1 seule étape avec temporisation fixe."""
    pipeline = build_pipeline("clock")
    assert len(pipeline) == 1
    assert pipeline[0].name == "clock"
    assert pipeline[0].fixed_sleep == CLOCK_DURATION


def test_build_pipeline_members() -> None:
    """Mode members : 1 étape avec attente de rafraîchissement Discord."""
    pipeline = build_pipeline("members")
    assert len(pipeline) == 1
    assert pipeline[0].name == "members"
    assert pipeline[0].wait_refresh_type == "members"


def test_build_pipeline_tiktok() -> None:
    """Mode tiktok : 1 étape avec attente de rafraîchissement TikTok."""
    pipeline = build_pipeline("tiktok")
    assert len(pipeline) == 1
    assert pipeline[0].name == "tiktok"
    assert pipeline[0].wait_refresh_type == "tiktok"


def test_build_pipeline_both() -> None:
    """Mode both : alternance horloge et membres Discord."""
    pipeline = build_pipeline("both")
    assert len(pipeline) == 2
    assert pipeline[0].name == "clock"
    assert pipeline[0].fixed_sleep == CLOCK_DURATION
    assert pipeline[1].name == "members"
    assert pipeline[1].timed_duration == COUNTER_DURATION


def test_build_pipeline_all() -> None:
    """Mode all : cycle complet horloge, Discord et TikTok."""
    pipeline = build_pipeline("all")
    assert len(pipeline) == 3
    assert pipeline[0].name == "clock"
    assert pipeline[1].name == "members"
    assert pipeline[2].name == "tiktok"
    assert pipeline[1].timed_duration == COUNTER_DURATION
    assert pipeline[2].timed_duration == COUNTER_DURATION


def test_build_pipeline_scene() -> None:
    """Mode scene : validation des calques et durée de rafraîchissement."""
    layers = [{"type": "text", "x": 0, "y": 0, "text": "Test"}]
    pipeline = build_pipeline("scene", layers)
    assert len(pipeline) == 1
    assert pipeline[0].name == "scene"
    assert pipeline[0].fixed_sleep == REFRESH_INTERVAL

    with pytest.raises(ValueError, match="Aucun calque défini"):
        build_pipeline("scene", None)
    with pytest.raises(ValueError, match="Aucun calque défini"):
        build_pipeline("scene", [])


def test_build_pipeline_invalid() -> None:
    """Mode inconnu lève ValueError."""
    with pytest.raises(ValueError, match="Mode d'affichage inconnu"):
        build_pipeline("unknown_mode")
