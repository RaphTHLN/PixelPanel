"""Tests pour le module panel.cli."""

import argparse
import base64
import io
import pytest
from PIL import Image

from panel.cli import (
    build_parser,
    handle_render_once,
    parse_animation_speed,
    parse_brightness,
)


def test_parse_brightness_valid() -> None:
    """Luminosités valides de 0 à 100."""
    assert parse_brightness("0") == 0
    assert parse_brightness("55") == 55
    assert parse_brightness("100") == 100


def test_parse_brightness_invalid_int() -> None:
    """Chaîne non numérique."""
    with pytest.raises(argparse.ArgumentTypeError, match="doit être un entier"):
        parse_brightness("abc")


def test_parse_brightness_out_of_range() -> None:
    """Valeurs hors de l'intervalle [0, 100]."""
    with pytest.raises(argparse.ArgumentTypeError, match="comprise entre 0 et 100"):
        parse_brightness("-1")
    with pytest.raises(argparse.ArgumentTypeError, match="comprise entre 0 et 100"):
        parse_brightness("101")


def test_parse_animation_speed_valid() -> None:
    """Vitesses valides de 40 à 1000 ms."""
    assert parse_animation_speed("40") == 40
    assert parse_animation_speed("120") == 120
    assert parse_animation_speed("1000") == 1000


def test_parse_animation_speed_invalid() -> None:
    """Valeurs non numériques ou hors limites."""
    with pytest.raises(argparse.ArgumentTypeError, match="doit être un entier"):
        parse_animation_speed("rapide")
    with pytest.raises(argparse.ArgumentTypeError, match="comprise entre 40 et 1000"):
        parse_animation_speed("39")
    with pytest.raises(argparse.ArgumentTypeError, match="comprise entre 40 et 1000"):
        parse_animation_speed("1001")


def test_build_parser_options() -> None:
    """Validation du parseur avec des options valides."""
    parser = build_parser()
    args = parser.parse_args(
        ["--display", "both", "--brightness", "75", "--preview-stream"]
    )
    assert args.display == "both"
    assert args.brightness == 75
    assert args.animation_style == "pulse_scan"
    assert args.animation_speed_ms == 120
    assert args.preview_stream is True


def test_handle_render_once_base64(capsys: pytest.CaptureFixture[str]) -> None:
    """--render-once avec --scene-json produit une chaîne base64 PNG 64×16 valide."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "--render-once",
            "--format",
            "base64",
            "--scene-json",
            '{"layers": [{"type": "text", "x": 0, "y": 0, "text": "BTC"}]}',
        ]
    )
    with pytest.raises(SystemExit) as exit_info:
        handle_render_once(parser, args)
    assert exit_info.value.code == 0
    captured = capsys.readouterr()
    b64 = captured.out.strip()
    raw = base64.b64decode(b64)
    img = Image.open(io.BytesIO(raw))
    assert img.size == (64, 16)
    assert img.format == "PNG"


def test_handle_render_once_missing_scene() -> None:
    """--render-once sans scène lève une erreur de parseur."""
    parser = build_parser()
    args = parser.parse_args(["--render-once"])
    with pytest.raises(SystemExit) as exit_info:
        handle_render_once(parser, args)
    assert exit_info.value.code == 2
