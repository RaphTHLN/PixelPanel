"""Tests pour le module panel.render."""

import base64
import io
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image, ImageSequence

from panel.render import (
    create_counter_animation,
    create_image_animation,
    create_member_image,
    create_test_pattern_hex,
    create_test_pattern_image,
    fit_text,
    generate_animation_frames,
    image_to_base64_png,
    load_scene,
    render_clock_image,
    render_flash_frames,
    render_scene,
)


def test_create_member_image_returns_pil_image() -> None:
    """create_member_image doit retourner un PIL.Image RGB de dimensions 64×16."""
    img_discord = create_member_image(1234, "members")
    assert isinstance(img_discord, Image.Image)
    assert img_discord.size == (64, 16)
    assert img_discord.mode == "RGB"

    img_tiktok = create_member_image("5678", "tiktok")
    assert isinstance(img_tiktok, Image.Image)
    assert img_tiktok.size == (64, 16)
    assert img_tiktok.mode == "RGB"


@pytest.mark.parametrize("text", ["0", "-3", "N/A", "21 417", "999 999", "1 234 567"])
def test_fit_text_fits_beside_icon(text: str) -> None:
    """Un compteur tient toujours dans les 47 colonnes à droite de l’icône."""
    mask = fit_text(text, 47)
    assert 0 < mask.width <= 47
    assert 0 < mask.height <= 16


def test_long_flash_scrolls_and_short_flash_does_not() -> None:
    """Un message trop large traverse l’écran, un message court reste centré."""
    assert len(render_flash_frames("Bravo !", "#ff5533", "static")) == 1
    frames = render_flash_frames("Nouvel abonné !", "#ff5533", "static")
    assert len(frames) > 16
    assert all(frame.size == (64, 16) for frame in frames)
    assert frames[8].getbbox() is not None


def test_fit_text_blank_does_not_crash() -> None:
    """Un texte sans pixel visible ne fait pas échouer le rendu."""
    assert fit_text(" ", 64).getbbox() is None


def test_scene_text_is_not_antialiased() -> None:
    """Chaque LED d’un texte est soit éteinte, soit à la couleur demandée."""
    layer = {"type": "text", "x": 0, "y": 0, "text": "Salut", "font_size": 11, "color": "#ffffff"}
    colors = {color for _, color in render_scene([layer], {}).getcolors()}
    assert colors == {(0, 0, 0), (255, 255, 255)}


def test_generate_animation_frames() -> None:
    """generate_animation_frames découpe l'animation selon le style choisi."""
    base = Image.new("RGB", (64, 16), "black")
    frames_pulse = generate_animation_frames(base, "pulse_scan")
    assert len(frames_pulse) == 8
    frames_static = generate_animation_frames(base, "static")
    assert len(frames_static) == 1
    with pytest.raises(ValueError, match="Style d’animation inconnu"):
        generate_animation_frames(base, "invalide")


def test_image_to_base64_png() -> None:
    """image_to_base64_png produit une chaîne base64 PNG décodable."""
    base = Image.new("RGB", (64, 16), "red")
    b64 = image_to_base64_png(base)
    raw = base64.b64decode(b64)
    recovered = Image.open(io.BytesIO(raw))
    assert recovered.size == (64, 16)
    assert recovered.format == "PNG"


def test_render_clock_image() -> None:
    """render_clock_image produit une image 64×16 contenant l'heure."""
    img = render_clock_image(datetime(2026, 1, 1, 14, 30))
    assert isinstance(img, Image.Image)
    assert img.size == (64, 16)
    assert img.mode == "RGB"


def test_create_image_animation_frames_and_duration() -> None:
    """Validation du nombre d'images et de la durée dans le GIF généré."""
    base = Image.new("RGB", (64, 16), "black")

    # Style pulse_scan : 8 niveaux de luminosité
    hex_pulse = create_image_animation(base, style="pulse_scan", frame_duration_ms=120)
    gif_pulse = Image.open(io.BytesIO(bytes.fromhex(hex_pulse)))
    frames_pulse = [frame.copy() for frame in ImageSequence.Iterator(gif_pulse)]
    assert len(frames_pulse) == 8
    assert gif_pulse.info.get("duration") == 120

    # Style static : 1 seule image
    hex_static = create_image_animation(base, style="static", frame_duration_ms=250)
    gif_static = Image.open(io.BytesIO(bytes.fromhex(hex_static)))
    frames_static = [frame.copy() for frame in ImageSequence.Iterator(gif_static)]
    assert len(frames_static) == 1
    assert gif_static.info.get("duration") == 250


def test_create_image_animation_invalid_params() -> None:
    """Style inconnu ou durée hors limites lèvent ValueError."""
    base = Image.new("RGB", (64, 16), "black")
    with pytest.raises(ValueError, match="Style d’animation inconnu"):
        create_image_animation(base, style="unknown_style")
    with pytest.raises(ValueError, match="comprise entre 40 et 1000 ms"):
        create_image_animation(base, frame_duration_ms=20)
    with pytest.raises(ValueError, match="comprise entre 40 et 1000 ms"):
        create_image_animation(base, frame_duration_ms=1500)


def test_create_counter_animation() -> None:
    """Génération de l'animation d'un compteur."""
    hex_anim = create_counter_animation(42, "members", "pulse_scan", 120)
    assert isinstance(hex_anim, str)
    assert len(hex_anim) > 0


def test_render_scene_valid() -> None:
    """Rendu d'une scène valide en image RGB 64×16."""
    layers = [
        {"type": "btc_logo", "x": 1, "y": 1},
        {"type": "discord_members", "x": 25, "y": 4, "font_size": 12, "color": "#00ff40"},
        {"type": "clock", "x": 0, "y": 0, "font_size": 8, "color": "#ffffff"},
        {"type": "text", "x": 10, "y": 0, "text": "BTC", "font_size": 8, "color": "#00ff40"},
    ]
    values = {
        "clock": "12:00",
        "discord_members": "1 234",
    }
    image = render_scene(layers, values)
    assert isinstance(image, Image.Image)
    assert image.size == (64, 16)
    assert image.mode == "RGB"


@pytest.mark.parametrize(
    "layer,expected_error",
    [
        ("pas un dict", "is not of type 'object'"),
        ({"type": "invalid_type", "x": 0, "y": 0}, "is not one of"),
        ({"type": "text", "x": -1, "y": 0}, "is less than the minimum of 0"),
        ({"type": "text", "x": 64, "y": 0}, "is greater than the maximum of 63"),
        ({"type": "text", "x": 0, "y": 16}, "is greater than the maximum of 15"),
        ({"type": "text", "x": True, "y": 0}, "is not of type 'integer'"),
        ({"type": "text", "x": 0, "y": 0, "color": "not-a-color"}, "does not match"),
        ({"type": "text", "x": 0, "y": 0, "font_size": 3}, "is less than the minimum of 4"),
        ({"type": "text", "x": 0, "y": 0, "font_size": 20}, "is greater than the maximum of 16"),
    ],
)
def test_render_scene_validation_errors(layer: object, expected_error: str) -> None:
    """render_scene valide strictement les propriétés de chaque calque via le schéma."""
    with pytest.raises(ValueError, match=expected_error):
        render_scene([layer], {})  # type: ignore[list-item]


def test_load_scene(tmp_path: Path) -> None:
    """Chargement et validation d'un fichier scene.json."""
    scene_file = tmp_path / "test_scene.json"
    scene_file.write_text(
        '{"name": "Test", "layers": [{"type": "text", "x": 0, "y": 0, "text": "OK"}]}',
        encoding="utf-8",
    )
    layers = load_scene(scene_file)
    assert len(layers) == 1
    assert layers[0]["text"] == "OK"


def test_create_test_pattern() -> None:
    """Motif de test des pixels."""
    pattern_img = create_test_pattern_image()
    assert pattern_img.size == (64, 16)
    pattern_hex = create_test_pattern_hex()
    assert isinstance(pattern_hex, str)
    assert len(pattern_hex) > 0


def test_render_flash_image() -> None:
    """Rendu d'un message flash centré en RGB 64×16."""
    from panel.render import render_flash_image
    img = render_flash_image("Bravo!", "#00ff40")
    assert isinstance(img, Image.Image)
    assert img.size == (64, 16)
    assert img.mode == "RGB"

