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
    LOGO_PATH,
    SCENE_LAYER_TYPES,
)


@functools.lru_cache(maxsize=32)
def get_font(size: int) -> ImageFont.FreeTypeFont:
    """Charge et met en cache la police Unifont à la taille demandée."""
    return ImageFont.truetype(str(FONT_PATH), size)


@functools.lru_cache(maxsize=8)
def tinted_logo(size: tuple[int, int] = (12, 12)) -> Image.Image:
    """Génère une version teintée en vert (#00ff40) du logo BTC redimensionné."""
    logo = Image.open(LOGO_PATH).convert("RGBA")
    logo.thumbnail(size, Image.Resampling.LANCZOS)
    alpha = logo.getchannel("A")
    green_logo = Image.new("RGBA", logo.size, (0, 255, 64, 0))
    green_logo.putalpha(alpha)
    return green_logo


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
    font = get_font(13)
    bbox = draw.textbbox((0, 0), time_str, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    x = (DISPLAY_WIDTH - text_width) // 2 - bbox[0]
    y = (DISPLAY_HEIGHT - text_height) // 2 - bbox[1]
    draw.text((x, y), time_str, font=font, fill="#00ff40")
    return image


def create_member_image(
    count: int | str, platform: Literal["members", "tiktok"] = "members"
) -> Image.Image:
    """Crée l’image 64×16 du compteur, avec un repère propre à chaque réseau."""
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
    draw = ImageDraw.Draw(image)
    if platform == "tiktok":
        draw.line((8, 3, 8, 10), fill="#00ff40", width=2)
        draw.line((8, 3, 16, 5), fill="#00ff40", width=2)
        draw.line((16, 5, 16, 11), fill="#00ff40", width=2)
        draw.ellipse((3, 9, 10, 15), fill="#00ff40")
        draw.ellipse((11, 10, 18, 15), fill="#00ff40")
    else:
        logo_green = tinted_logo((12, 12))
        image.paste(
            logo_green,
            ((20 - logo_green.width) // 2, (DISPLAY_HEIGHT - logo_green.height) // 2),
            logo_green,
        )

    draw.line((21, 2, 21, 13), fill="#005020")

    number = f"{count:,}".replace(",", " ") if isinstance(count, int) else str(count)
    available_width = DISPLAY_WIDTH - 24
    font_size = 16
    number_font = get_font(font_size)
    while draw.textbbox((0, 0), number, font=number_font)[2] > available_width:
        font_size = max(4, font_size - 1)
        number_font = get_font(font_size)
        if font_size == 4:
            break

    center_x = 43
    number_box = draw.textbbox((0, 0), number, font=number_font)
    draw.text(
        (
            center_x - (number_box[2] - number_box[0]) // 2,
            (DISPLAY_HEIGHT - (number_box[3] - number_box[1])) // 2
            - number_box[1],
        ),
        number,
        font=number_font,
        fill="#00ff40",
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
                fill="#005020",
            )
        frames.append(frame)
    return frames


def create_image_animation(
    image: Image.Image, style: str = "pulse_scan", frame_duration_ms: int = 120
) -> str:
    """Anime une image avec une pulsation et/ou un balayage lumineux."""
    if not 40 <= frame_duration_ms <= 1000:
        raise ValueError("La durée d’image doit être comprise entre 40 et 1000 ms")

    frames = generate_animation_frames(image, style)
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
    image = Image.new("RGB", (DISPLAY_WIDTH, DISPLAY_HEIGHT), "black")
    draw = ImageDraw.Draw(image)
    for index, layer in enumerate(layers):
        if not isinstance(layer, dict):
            raise ValueError(f"Le calque {index + 1} doit être un objet")
        layer_type = layer.get("type")
        if layer_type not in SCENE_LAYER_TYPES:
            raise ValueError(f"Type de calque inconnu : {layer_type}")
        x, y = layer.get("x"), layer.get("y")
        if (
            not isinstance(x, int)
            or isinstance(x, bool)
            or not isinstance(y, int)
            or isinstance(y, bool)
            or not (0 <= x < DISPLAY_WIDTH and 0 <= y < DISPLAY_HEIGHT)
        ):
            raise ValueError(f"Position invalide pour le calque {index + 1}")

        if layer_type == "btc_logo":
            green_logo = tinted_logo((19, 13))
            image.paste(green_logo, (x, y), green_logo)
            continue

        color = layer.get("color", "#00ff40")
        if not isinstance(color, str):
            raise ValueError(f"Couleur invalide pour le calque {index + 1}")
        try:
            ImageColor.getrgb(color)
        except ValueError as error:
            raise ValueError(f"Couleur invalide pour le calque {index + 1}") from error

        if layer_type == "text":
            text = layer.get("text", "")
        elif layer_type == "clock":
            text = values.get("clock", datetime.now().strftime("%H:%M"))
        else:
            text = values.get(layer_type, "----")
        if not isinstance(text, str):
            text = str(text)

        font_size = layer.get("font_size", 8)
        if not isinstance(font_size, int) or not 4 <= font_size <= 16:
            raise ValueError(f"Taille de police invalide pour le calque {index + 1}")
        font = get_font(font_size)
        draw.text((x, y), text, font=font, fill=color)
    return image


def load_scene(path: Path) -> list[dict[str, object]]:
    """Charge et valide les calques d’une scène JSON."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Impossible de lire la scène {path}: {error}") from error
    if not isinstance(document, dict) or not isinstance(document.get("layers"), list):
        raise ValueError("La scène doit contenir une liste « layers »")
    layers = document["layers"]
    render_scene(layers, {})
    return layers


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
