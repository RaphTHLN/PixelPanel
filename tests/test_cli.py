"""Tests pour le module panel.cli."""

import argparse
import pytest

from panel.cli import (
    build_parser,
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
    args = parser.parse_args(["--display", "both", "--brightness", "75"])
    assert args.display == "both"
    assert args.brightness == 75
    assert args.animation_style == "pulse_scan"
    assert args.animation_speed_ms == 120
