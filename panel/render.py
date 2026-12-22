"""Rendu graphique Pillow pour la matrice 64×16 du panneau iPixel Color."""

import base64
import functools
import io
import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from PIL import Image, ImageColor, ImageDraw, ImageEnhance, ImageFont

from panel.config import (
    ANIMATION_STYLES,
    DISPLAY_HEIGHT,
    DISPLAY_WIDTH,
    FONT_PATH,
    SCENE_LAYER_TYPES,
)
from panel.schema import validate_scene_dict, validate_scene_layers


ICONS = {
    "discord": (
        "...##....##...",
        "..##########..",
        ".############.",
        ".############.",
        "####..##..####",
        "####..##..####",
        "##############",
        "##############",
        "###.######.###",
        ".###......###.",
    ),
    "tiktok": (
        "....##...",
        "....##...",
        "....####.",
        "....#####",
        "....##...",
        "..####...",
        ".#####...",
        "##..##...",
        "##..##...",
        "######...",
        ".####....",
    ),
    "logo": (
        "########..########",
        "########..########",
        "##....##..##....##",
        "##....##..##....##",
        "##....##..##....##",
        "########..########",
        "########..########",
        "##........##......",
        "##........##......",
        "##........##......",
        "##........##......",
        "##........##......",
    ),
}


@functools.lru_cache(maxsize=32)
def get_font(size: int) -> ImageFont.FreeTypeFont:
    """Charge et met en cache la police Unifont à la taille demandée."""
    return ImageFont.truetype(str(FONT_PATH), size)


def draw_icon(
    image: Image.Image, name: str, position: tuple[int, int], color: str
) -> None:
    """Dessine une icône pixel par pixel ; les points restent transparents."""
    x, y = position
    pixels = [
        (x + column, y + row)
        for row, line in enumerate(ICONS[name])
        for column, cell in enumerate(line)
        if cell == "#"
    ]
    ImageDraw.Draw(image).point(pixels, fill=color)


def fit_text(text: str, max_width: int) -> Image.Image:
    """Rend un texte net (sans anticrénelage), au plus grand corps qui tient en largeur."""
    for size in range(16, 7, -1):
        font = get_font(size)
        mask = Image.new("1", (len(text) * 2 * size + 1, 2 * size))
        draw = ImageDraw.Draw(mask)
        x = 0
        for char in text:
            if char.isspace():
                x += 3
                continue
            left, _, right, _ = font.getbbox(char, mode="1")
            draw.text((x - left, 0), char, font=font, fill=1)
            x += right - left + 1
        mask = mask.crop(mask.getbbox())
        if mask.width <= max_width:
            break
    return mask


def image_to_hex(image: Image.Image, format: str = "PNG") -> str:
    """Sérialise une image PIL en chaîne hexadécimale."""
    output = io.BytesIO()
    image.save(output, format=format)
    return output.getvalue().hex()


def image_to_base64_png(image: Image.Image) -> str:
    """Encode une image PIL en chaîne PNG base64."""
    output = io.BytesIO()
    image.save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode("ascii")


def render_clock_image(now: datetime | None = None) -> Image.Image:
    """Génère l'image 64×16 de l'horloge avec la police Unifont."""
    if now is None:
        now = datetime.now()
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
    draw = ImageDraw.Draw(image)
    time_str = now.strftime("%H:%M")
    mask = fit_text(time_str, DISPLAY_WIDTH)
    draw.bitmap(
        ((DISPLAY_WIDTH - mask.width) // 2, (DISPLAY_HEIGHT - mask.height) // 2),
        mask,
        fill="#00ff40",
    )
    return image


def create_member_image(
    count: int | str, platform: Literal["members", "tiktok"] = "members"
) -> Image.Image:
    """Crée l’image 64×16 du compteur, avec un repère propre à chaque réseau."""
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
    draw = ImageDraw.Draw(image)
    if platform == "tiktok":
        draw_icon(image, "tiktok", (2, 2), "#25f4ee")
        draw_icon(image, "tiktok", (4, 3), "#fe2c55")
        draw_icon(image, "tiktok", (3, 2), "#ffffff")
    else:
        draw_icon(image, "discord", (1, 3), "#5865f2")

    number = f"{count:,}".replace(",", " ") if isinstance(count, int) else str(count)
    left = 17
    available_width = DISPLAY_WIDTH - left
    mask = fit_text(number, available_width)
    draw.bitmap(
        (
            left + max(0, (available_width - mask.width) // 2),
            (DISPLAY_HEIGHT - mask.height) // 2,
        ),
        mask,
        fill="#ffffff",
    )
    return image


def generate_animation_frames(
    image: Image.Image, style: str = "pulse_scan"
) -> list[Image.Image]:
    """Génère la liste des images successives d'une animation."""
    if style not in ANIMATION_STYLES:
        raise ValueError(f"Style d’animation inconnu : {style}")

    frames: list[Image.Image] = []
    levels = (
        (1.0,)
        if style in ("scan", "static")
        else (0.6, 0.75, 0.9, 1.0, 0.9, 0.75, 0.6, 0.75)
    )
    for index, level in enumerate(levels):
        frame = ImageEnhance.Brightness(image).enhance(level)
        if style in ("pulse_scan", "scan"):
            scan_x = (
                0
                if len(levels) == 1
                else round(index * (DISPLAY_WIDTH - 1) / (len(levels) - 1))
            )
            ImageDraw.Draw(frame).line(
                (scan_x, 0, scan_x, frame.height - 1),
                fill="#404040",
            )
        frames.append(frame)
    return frames


def create_image_animation(
    image: Image.Image, style: str = "pulse_scan", frame_duration_ms: int = 120
) -> str:
    """Anime une image avec une pulsation et/ou un balayage lumineux."""
    if not 40 <= frame_duration_ms <= 1000:
        raise ValueError("La durée d’image doit être comprise entre 40 et 1000 ms")

    return encode_gif_hex(generate_animation_frames(image, style), frame_duration_ms)


def encode_gif_hex(frames: list[Image.Image], frame_duration_ms: int) -> str:
    """Encode des images successives en GIF bouclé, sérialisé en hexadécimal."""
    output = io.BytesIO()
    frames[0].save(
        output,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=frame_duration_ms,
        loop=0,
        optimize=False,
    )
    return output.getvalue().hex()


def create_counter_animation(
    count: int | str,
    platform: Literal["members", "tiktok"],
    style: str = "pulse_scan",
    frame_duration_ms: int = 120,
) -> str:
    """Crée l’animation d’un compteur en GIF."""
    base = create_member_image(count, platform)
    return create_image_animation(base, style, frame_duration_ms)


def render_scene(
    layers: list[dict[str, object]], values: dict[str, str]
) -> Image.Image:
    """Rend des calques de scène en image à la résolution native du panneau."""
    validate_scene_layers(layers)
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"  # l’anticrénelage laisse des LED à demi allumées
    for layer in layers:
        layer_type = layer["type"]
        x, y = int(layer["x"]), int(layer["y"])

        if layer_type == "btc_logo":
            draw_icon(image, "logo", (x, y), "#ffb000")
            continue

        color = str(layer.get("color", "#00ff40"))
        if layer_type == "text":
            text = str(layer.get("text", ""))
        elif layer_type == "clock":
            text = values.get("clock", datetime.now().strftime("%H:%M"))
        else:
            text = values.get(layer_type, "----")

        font_size = int(layer.get("font_size", 8))
        font = get_font(font_size)
        draw.text((x, y), text, font=font, fill=color)
    return image


def load_scene(path: Path) -> list[dict[str, object]]:
    """Charge et valide les calques d’une scène JSON."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Impossible de lire la scène {path}: {error}") from error
    validate_scene_dict(document)
    return document["layers"]


def create_test_pattern_image() -> Image.Image:
    """Génère des bandes de couleur pour tester les pixels du panneau."""
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
    draw = ImageDraw.Draw(image)
    colors = (
        "#ff0000",
        "#ff8000",
        "#ffff00",
        "#00ff00",
        "#00ffff",
        "#0000ff",
        "#8000ff",
        "#ffffff",
    )
    for index, color in enumerate(colors):
        draw.rectangle(
            (index * 8, 0, index * 8 + 7, DISPLAY_HEIGHT - 1),
            fill=color,
        )
    return image


def create_test_pattern_hex() -> str:
    """Génère l'hexadécimal PNG des bandes de couleur de test."""
    output = io.BytesIO()
    create_test_pattern_image().save(output, format="PNG")
    return output.getvalue().hex()


def render_flash_image(text: str, color: str = "#00ff40") -> Image.Image:
    """Rend un message flash textuel centré sur la matrice 64×16."""
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
    draw = ImageDraw.Draw(image)
    try:
        rgb = ImageColor.getrgb(color)
    except ValueError:
        rgb = (0, 255, 64)

    mask = fit_text(text, DISPLAY_WIDTH)
    draw.bitmap(
        (max(0, (DISPLAY_WIDTH - mask.width) // 2), (DISPLAY_HEIGHT - mask.height) // 2),
        mask,
        fill=rgb,
    )
    return image


def render_flash_frames(
    text: str, color: str = "#00ff40", style: str = "pulse_scan"
) -> list[Image.Image]:
    """Anime un message flash ; un texte trop large pour la matrice défile."""
    if fit_text(text, DISPLAY_WIDTH).width <= DISPLAY_WIDTH:
        return generate_animation_frames(render_flash_image(text, color), style)
    mask = fit_text(text, len(text) * DISPLAY_WIDTH)
    frames = []
    for x in range(DISPLAY_WIDTH, -mask.width, -4):
        frame = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
        ImageDraw.Draw(frame).bitmap(
            (x, (DISPLAY_HEIGHT - mask.height) // 2), mask, fill=color
        )
        frames.append(frame)
    return frames
