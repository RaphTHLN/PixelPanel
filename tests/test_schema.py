"""Tests pour la validation JSON Schema (panel.schema)."""

import pytest

from panel.cli import build_parser, handle_validate_scene
from panel.schema import (
    ANIMATION_STYLES,
    SCENE_LAYER_TYPES,
    validate_scene_dict,
    validate_scene_layers,
)


def test_schema_definitions_loaded() -> None:
    """Les types et styles sont correctement extraits du schéma JSON."""
    assert "text" in SCENE_LAYER_TYPES
    assert "btc_logo" in SCENE_LAYER_TYPES
    assert "discord_members" in SCENE_LAYER_TYPES
    assert "pulse_scan" in ANIMATION_STYLES
    assert "static" in ANIMATION_STYLES


def test_validate_scene_valid_full() -> None:
    """Scène complète avec tous les champs valides."""
    doc = {
        "name": "Scène complète",
        "animation_style": "pulse_scan",
        "animation_speed_ms": 150,
        "layers": [
            {"type": "btc_logo", "x": 0, "y": 0},
            {
                "type": "text",
                "x": 10,
                "y": 2,
                "color": "#00ff40",
                "font_size": 8,
                "text": "Hello",
            },
            {"type": "clock", "x": 20, "y": 4, "color": "#ffffff", "font_size": 12},
            {"type": "discord_members", "x": 30, "y": 4},
            {"type": "discord_online", "x": 40, "y": 4},
            {"type": "tiktok_followers", "x": 50, "y": 4},
        ],
    }
    validate_scene_dict(doc)
    validate_scene_layers(doc["layers"])


def test_validate_scene_minimal() -> None:
    """Scène minimale avec uniquement layers vide."""
    validate_scene_dict({"layers": []})
    validate_scene_layers([])


def test_validate_scene_non_dict() -> None:
    """Une scène non-dictionnaire doit être rejetée."""
    with pytest.raises(ValueError, match="doit être un objet JSON"):
        validate_scene_dict("not-a-dict")


def test_validate_scene_layers_non_list() -> None:
    """Des calques non-liste doivent être rejetés."""
    with pytest.raises(ValueError, match="sous forme de liste"):
        validate_scene_layers("not-a-list")


@pytest.mark.parametrize(
    "invalid_doc,error_keyword",
    [
        ({}, "layers"),
        ({"layers": [{"x": 0, "y": 0}]}, "type"),
        ({"layers": [{"type": "text", "y": 0}]}, "x"),
        ({"layers": [{"type": "text", "x": 0}]}, "y"),
        ({"layers": [{"type": "unknown_type", "x": 0, "y": 0}]}, "is not one of"),
        ({"layers": [{"type": "text", "x": -1, "y": 0}]}, "is less than the minimum of 0"),
        ({"layers": [{"type": "text", "x": 64, "y": 0}]}, "is greater than the maximum of 63"),
        ({"layers": [{"type": "text", "x": 0, "y": -1}]}, "is less than the minimum of 0"),
        ({"layers": [{"type": "text", "x": 0, "y": 16}]}, "is greater than the maximum of 15"),
        ({"layers": [{"type": "text", "x": 0, "y": 0, "color": "red"}]}, "does not match"),
        ({"layers": [{"type": "text", "x": 0, "y": 0, "color": "#fff"}]}, "does not match"),
        ({"layers": [{"type": "text", "x": 0, "y": 0, "font_size": 3}]}, "is less than the minimum of 4"),
        ({"layers": [{"type": "text", "x": 0, "y": 0, "font_size": 17}]}, "is greater than the maximum of 16"),
        ({"layers": [{"type": "text", "x": 0, "y": 0, "text": "A" * 41}]}, "is too long"),
        ({"layers": [{"type": "text", "x": 0, "y": 0, "extra_field": 123}]}, "Additional properties are not allowed"),
        ({"animation_style": "unknown_anim", "layers": []}, "is not one of"),
        ({"animation_speed_ms": 20, "layers": []}, "is less than the minimum of 40"),
        ({"animation_speed_ms": 1200, "layers": []}, "is greater than the maximum of 1000"),
    ],
)
def test_validate_scene_rejections(invalid_doc: dict[str, object], error_keyword: str) -> None:
    """Le schéma JSON rejette strictement les calques et valeurs hors bornes."""
    with pytest.raises(ValueError, match=error_keyword):
        validate_scene_dict(invalid_doc)


def test_cli_validate_scene_valid(capsys: pytest.CaptureFixture[str]) -> None:
    """--validate-scene avec scène valide sort avec le code 0."""
    parser = build_parser()
    args = parser.parse_args(
        ["--validate-scene", "--scene-json", '{"layers": [{"type": "text", "x": 0, "y": 0}]}']
    )
    with pytest.raises(SystemExit) as exit_info:
        handle_validate_scene(parser, args)
    assert exit_info.value.code == 0
    assert "Scène valide." in capsys.readouterr().out


def test_cli_validate_scene_invalid(capsys: pytest.CaptureFixture[str]) -> None:
    """--validate-scene avec scène invalide sort avec le code 1 et message d'erreur."""
    parser = build_parser()
    args = parser.parse_args(
        ["--validate-scene", "--scene-json", '{"layers": [{"type": "invalid_type", "x": 0, "y": 0}]}']
    )
    with pytest.raises(SystemExit) as exit_info:
        handle_validate_scene(parser, args)
    assert exit_info.value.code == 1
    assert "is not one of" in capsys.readouterr().err
