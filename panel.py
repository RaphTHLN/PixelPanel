#!/usr/bin/env python3
"""Horloge et compteur de membres BreakTheCode pour un panneau iPixel Color."""

import argparse
import asyncio
import io
import json
import logging
import os
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal

import requests
from PIL import Image, ImageColor, ImageDraw, ImageEnhance, ImageFont
import pypixelcolor
from pypixelcolor import AsyncClient


# Réglages modifiables
def load_panel_mac() -> str:
    """Lit l’adresse BLE depuis l’environnement ou le fichier local .env."""
    address = os.environ.get("PANEL_MAC", "").strip()
    if address:
        return address
    try:
        lines = Path(__file__).with_name(".env").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return ""
    for line in lines:
        key, separator, value = line.partition("=")
        if separator and key.strip() == "PANEL_MAC":
            return value.strip().strip("\"'")
    return ""


PANEL_MAC = load_panel_mac()
INVITE_CODE = "breakthecode"
TIKTOK_USERNAME = "gabrielleintech"
TIKTOK_URL = f"https://www.tiktok.com/@{TIKTOK_USERNAME}"
LOGO_PATH = Path(__file__).with_name("BTC.png")
DISPLAY_WIDTH = 64
DISPLAY_HEIGHT = 16
CLOCK_DURATION = 20
COUNTER_DURATION = 10
REFRESH_INTERVAL = 60
TIKTOK_REFRESH_INTERVAL = 300
BRIGHTNESS = 55
CLOCK_STYLE = 1
INITIAL_BACKOFF = 2
MAX_BACKOFF = 60
FONT_PATH = Path(pypixelcolor.__file__).parent / "fonts/unifont.otf"
ANIMATION_STYLES = ("pulse_scan", "pulse", "scan", "static")
SCENE_LAYER_TYPES = (
    "text",
    "clock",
    "discord_members",
    "discord_online",
    "tiktok_followers",
    "btc_logo",
)

DISCORD_URL = (
    f"https://discord.com/api/v10/invites/{INVITE_CODE}?with_counts=true"
)


class DiscordRateLimitedError(Exception):
    """Rate limit Discord en respectant son délai Retry-After."""

    def __init__(self, retry_after: float | None) -> None:
        self.retry_after = retry_after
        super().__init__(f"limite de débit Discord (Retry-After={retry_after})")


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("breakthecode-panel")


def retry_after_seconds(value: str | None) -> float | None:
    """Interprète Retry-After, fourni en secondes ou sous forme de date HTTP."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def parse_brightness(value: str) -> int:
    """Valide la luminosité fournie en option de commande."""
    try:
        level = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("la luminosité doit être un entier") from error
    if not 0 <= level <= 100:
        raise argparse.ArgumentTypeError("la luminosité doit être comprise entre 0 et 100")
    return level


def parse_animation_speed(value: str) -> int:
    """Valide la durée de chaque image animée."""
    try:
        speed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("la durée doit être un entier") from error
    if not 40 <= speed <= 1000:
        raise argparse.ArgumentTypeError(
            "la durée d’image doit être comprise entre 40 et 1000 ms"
        )
    return speed


def fetch_member_count() -> tuple[int, int | None]:
    """Récupère les compteurs publics; aucune authentification n'est utilisée."""
    response = requests.get(DISCORD_URL, timeout=10)
    if response.status_code == 429:
        wait = retry_after_seconds(response.headers.get("Retry-After"))
        raise DiscordRateLimitedError(wait)
    response.raise_for_status()

    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("réponse Discord JSON invalide")
    members = data.get("approximate_member_count")
    presences = data.get("approximate_presence_count")
    if not isinstance(members, int) or isinstance(members, bool) or members < 0:
        raise ValueError("réponse Discord sans approximate_member_count valide")
    if not isinstance(presences, int) or isinstance(presences, bool):
        presences = None
    return members, presences


class TikTokStateParser(HTMLParser):
    """Extrait l’état JSON intégré à la page publique TikTok."""

    def __init__(self) -> None:
        super().__init__()
        self._reading_state = False
        self.state_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("id") == "__UNIVERSAL_DATA_FOR_REHYDRATION__":
            self._reading_state = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._reading_state:
            self._reading_state = False

    def handle_data(self, data: str) -> None:
        if self._reading_state:
            self.state_chunks.append(data)


def fetch_tiktok_follower_count() -> int:
    """Lit le compteur public TikTok intégré à la page du profil."""
    response = requests.get(
        TIKTOK_URL,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=15,
    )
    response.raise_for_status()

    parser = TikTokStateParser()
    parser.feed(response.text)
    if not parser.state_chunks:
        raise ValueError("état public TikTok absent de la page")

    state = json.loads("".join(parser.state_chunks))
    if not isinstance(state, dict):
        raise ValueError("état public TikTok invalide")
    default_scope = state.get("__DEFAULT_SCOPE__")
    user_detail = (
        default_scope.get("webapp.user-detail")
        if isinstance(default_scope, dict)
        else None
    )
    user_info = user_detail.get("userInfo") if isinstance(user_detail, dict) else None
    if not isinstance(user_info, dict):
        raise ValueError("informations du profil TikTok absentes")

    profile_user = user_info.get("user")
    username = (
        profile_user.get("uniqueId") if isinstance(profile_user, dict) else None
    )
    if (
        not isinstance(username, str)
        or username.casefold() != TIKTOK_USERNAME.casefold()
    ):
        raise ValueError(f"profil TikTok inattendu : @{username}")

    stats = user_info.get("statsV2")
    follower_count = stats.get("followerCount") if isinstance(stats, dict) else None
    if isinstance(follower_count, bool):
        raise ValueError("compteur d’abonnés TikTok invalide")
    try:
        count = int(follower_count)
    except (TypeError, ValueError) as error:
        raise ValueError("compteur d’abonnés TikTok absent ou invalide") from error
    if count < 0:
        raise ValueError("compteur d’abonnés TikTok négatif")
    return count


def create_member_image(
    count: int | str, platform: Literal["members", "tiktok"] = "members"
) -> str:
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
        logo = Image.open(LOGO_PATH).convert("RGBA")
        logo.thumbnail((12, 12), Image.Resampling.LANCZOS)
        logo_alpha = logo.getchannel("A")
        logo_green = Image.new("RGBA", logo.size, (0, 255, 64, 0))
        logo_green.putalpha(logo_alpha)
        image.paste(
            logo_green,
            ((20 - logo.width) // 2, (DISPLAY_HEIGHT - logo.height) // 2),
            logo_green,
        )

    draw.line((21, 2, 21, 13), fill="#005020")

    number = f"{count:,}".replace(",", " ") if isinstance(count, int) else count
    available_width = DISPLAY_WIDTH - 24
    number_font = ImageFont.truetype(str(FONT_PATH), 16)
    while draw.textbbox((0, 0), number, font=number_font)[2] > available_width:
        number_font = ImageFont.truetype(
            str(FONT_PATH), max(4, number_font.size - 1)
        )
        if number_font.size == 4:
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

    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue().hex()


def create_counter_animation(
    count: int | str,
    platform: Literal["members", "tiktok"],
    style: str = "pulse_scan",
    frame_duration_ms: int = 120,
) -> str:
    """Crée l’animation d’un compteur en GIF."""
    base = Image.open(
        io.BytesIO(bytes.fromhex(create_member_image(count, platform)))
    ).convert("RGB")
    return create_image_animation(base, style, frame_duration_ms)


def create_image_animation(
    image: Image.Image, style: str = "pulse_scan", frame_duration_ms: int = 120
) -> str:
    """Anime une image avec une pulsation et/ou un balayage lumineux."""
    if style not in ANIMATION_STYLES:
        raise ValueError(f"Style d’animation inconnu : {style}")
    if not 40 <= frame_duration_ms <= 1000:
        raise ValueError("La durée d’image doit être comprise entre 40 et 1000 ms")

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
            logo = Image.open(LOGO_PATH).convert("RGBA")
            logo.thumbnail((19, 13), Image.Resampling.LANCZOS)
            alpha = logo.getchannel("A")
            green_logo = Image.new("RGBA", logo.size, (0, 255, 64, 0))
            green_logo.putalpha(alpha)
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
        font = ImageFont.truetype(str(FONT_PATH), font_size)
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


def create_test_pattern_hex() -> str:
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
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue().hex()


async def execute_panel_action(
    action: str, brightness: int, orientation: int
) -> None:
    """Exécute une commande ponctuelle demandée explicitement depuis l’interface."""
    client = AsyncClient(PANEL_MAC)
    connected = False
    try:
        logger.info("Connexion BLE pour l’action « %s ».", action)
        await client.connect()
        connected = True
        logger.info("Panneau connecté.")

        if action == "power_on":
            await client.set_power(True)
            await client.set_brightness(brightness)
        elif action == "power_off":
            await client.set_power(False)
        elif action == "brightness":
            await client.set_brightness(brightness)
        elif action == "orientation":
            await client.set_orientation(orientation)
        elif action == "test_pattern":
            logger.info("Affichage du motif de test.")
            await client.send_image_hex(
                hex_string=create_test_pattern_hex(),
                file_extension=".png",
                resize_method="fit",
            )
        elif action == "reconnect":
            info = client.get_device_info()
            logger.info("BLE opérationnel : %s.", info)
        else:
            raise ValueError(f"Action panneau inconnue : {action}")
        logger.info("Action « %s » terminée.", action)
    finally:
        if connected:
            try:
                await client.disconnect()
            except Exception as error:
                logger.warning("Déconnexion après commande : %s", error)


async def main(
    display_mode: str,
    brightness: int,
    scene_layers: list[dict[str, object]] | None = None,
    animation_style: str = "pulse_scan",
    animation_speed_ms: int = 120,
) -> None:
    client = AsyncClient(PANEL_MAC)
    connected = False
    cached_count: int | None = None
    cached_presence_count: int | None = None
    cached_tiktok_count: int | None = None
    previous_displayed_counts: dict[str, int | None] = {
        "members": None,
        "tiktok": None,
    }
    next_refresh_at = 0.0
    next_tiktok_refresh_at = 0.0

    async def disconnect() -> None:
        nonlocal connected
        try:
            await client.disconnect()
        except Exception as error:
            logger.warning("Déconnexion BLE: %s", error)
        finally:
            connected = False

    async def run_ble(action, description: str) -> None:
        """Relance l'opération BLE en recréant le client après une erreur."""
        nonlocal client, connected
        delay = INITIAL_BACKOFF
        while True:
            try:
                if not connected:
                    logger.info("Connexion BLE à %s...", PANEL_MAC)
                    await client.connect()
                    connected = True
                    logger.info("Panneau connecté.")
                    await client.set_brightness(brightness)
                await action()
                return
            except Exception as error:
                logger.error("%s impossible: %s", description, error)
                await disconnect()
                client = AsyncClient(PANEL_MAC)
                logger.warning("Nouvelle tentative BLE dans %s s.", delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, MAX_BACKOFF)

    async def refresh_count() -> int | None:
        nonlocal cached_count, cached_presence_count, next_refresh_at
        now = time.monotonic()
        if now < next_refresh_at:
            return cached_count

        # Une tentative au plus par intervalle, même si l'API renvoie une erreur.
        next_refresh_at = now + REFRESH_INTERVAL
        try:
            cached_count, cached_presence_count = await asyncio.to_thread(
                fetch_member_count
            )
            logger.info(
                "Discord: %s membres approximatifs, %s présents.",
                f"{cached_count:,}".replace(",", " "),
                (
                    f"{cached_presence_count:,}".replace(",", " ")
                    if cached_presence_count is not None
                    else "présence inconnue"
                ),
            )
        except DiscordRateLimitedError as error:
            logger.warning(
                "Discord limite les requêtes; conservation du compteur connu."
            )
            if error.retry_after is not None:
                next_refresh_at = max(
                    next_refresh_at, time.monotonic() + error.retry_after
                )
        except (requests.RequestException, ValueError, TypeError) as error:
            logger.warning(
                "Échec de la mise à jour Discord (%s); conservation de la dernière valeur.",
                error,
            )
        return cached_count

    async def refresh_tiktok_count() -> int | None:
        nonlocal cached_tiktok_count, next_tiktok_refresh_at
        now = time.monotonic()
        if now < next_tiktok_refresh_at:
            return cached_tiktok_count

        next_tiktok_refresh_at = now + TIKTOK_REFRESH_INTERVAL
        try:
            cached_tiktok_count = await asyncio.to_thread(
                fetch_tiktok_follower_count
            )
            logger.info(
                "TikTok @%s : %s abonnés.",
                TIKTOK_USERNAME,
                f"{cached_tiktok_count:,}".replace(",", " "),
            )
        except (requests.RequestException, ValueError, TypeError) as error:
            logger.warning(
                "Échec de la mise à jour TikTok (%s); "
                "conservation de la dernière valeur connue.",
                error,
            )
        return cached_tiktok_count

    async def show_clock() -> None:
        logger.info("Affichage de l’horloge.")
        await run_ble(
            lambda: client.set_clock_mode(
                style=CLOCK_STYLE, show_date=False, format_24=True
            ),
            "Mode horloge",
        )

    async def show_counter(
        count: int | str, platform: Literal["members", "tiktok"]
    ) -> None:
        source = "Discord" if platform == "members" else "TikTok"
        logger.info("Affichage du compteur %s: %s.", source, count)
        gif_hex = create_counter_animation(
            count, platform, animation_style, animation_speed_ms
        )
        await run_ble(
            lambda: client.send_image_hex(
                hex_string=gif_hex,
                file_extension=".gif",
                resize_method="fit",
            ),
            "Image du compteur",
        )

    async def display_counter(
        platform: Literal["members", "tiktok"], count: int | None
    ) -> None:
        previous_count = previous_displayed_counts[platform]
        if count is not None and previous_count is not None:
            delta = count - previous_count
            if delta:
                accent = f"+{delta}" if delta > 0 else str(delta)
                await show_counter(accent, platform)
                await asyncio.sleep(1.5)

        await show_counter(count if count is not None else "N/A", platform)
        if count is not None:
            previous_displayed_counts[platform] = count

    try:
        if display_mode == "clock":
            while True:
                await show_clock()
                await asyncio.sleep(CLOCK_DURATION)

        if display_mode in ("members", "tiktok"):
            platform: Literal["members", "tiktok"] = (
                "members" if display_mode == "members" else "tiktok"
            )
            refresh = (
                refresh_count if platform == "members" else refresh_tiktok_count
            )
            while True:
                await display_counter(platform, await refresh())
                refresh_at = (
                    next_refresh_at
                    if platform == "members"
                    else next_tiktok_refresh_at
                )
                await asyncio.sleep(max(0, refresh_at - time.monotonic()))

        if display_mode == "scene":
            if not scene_layers:
                raise ValueError("Aucun calque défini pour la scène personnalisée.")
            while True:
                await refresh_count()
                await refresh_tiktok_count()
                values = {
                    "clock": datetime.now().strftime("%H:%M"),
                    "discord_members": (
                        f"{cached_count:,}".replace(",", " ")
                        if cached_count is not None
                        else "----"
                    ),
                    "discord_online": (
                        f"{cached_presence_count:,}".replace(",", " ")
                        if cached_presence_count is not None
                        else "----"
                    ),
                    "tiktok_followers": (
                        f"{cached_tiktok_count:,}".replace(",", " ")
                        if cached_tiktok_count is not None
                        else "----"
                    ),
                }
                scene_image = render_scene(scene_layers, values)
                scene_gif = create_image_animation(
                    scene_image, animation_style, animation_speed_ms
                )
                logger.info("Affichage de la scène personnalisée.")
                await run_ble(
                    lambda: client.send_image_hex(
                        hex_string=scene_gif,
                        file_extension=".gif",
                        resize_method="fit",
                    ),
                    "Scène personnalisée",
                )
                await asyncio.sleep(REFRESH_INTERVAL)

        while True:
            await show_clock()
            await asyncio.sleep(CLOCK_DURATION)

            count = await refresh_count()
            counter_started_at = time.monotonic()
            await display_counter("members", count)

            remaining = COUNTER_DURATION - (time.monotonic() - counter_started_at)
            if remaining > 0:
                await asyncio.sleep(remaining)

            if display_mode == "all":
                count = await refresh_tiktok_count()
                counter_started_at = time.monotonic()
                await display_counter("tiktok", count)

                remaining = COUNTER_DURATION - (
                    time.monotonic() - counter_started_at
                )
                if remaining > 0:
                    await asyncio.sleep(remaining)
    finally:
        if connected:
            logger.info("Déconnexion du panneau...")
            await disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--display",
        choices=("clock", "members", "tiktok", "both", "all", "scene"),
        help="Choix d’affichage (sans option, un menu est proposé au lancement).",
    )
    parser.add_argument(
        "--scene-file",
        type=Path,
        help="Fichier JSON de calques utilisé avec --display scene.",
    )
    parser.add_argument(
        "--brightness",
        type=parse_brightness,
        metavar="0..100",
        default=BRIGHTNESS,
        help=f"Luminosité du panneau de 0 à 100 (défaut : {BRIGHTNESS}).",
    )
    parser.add_argument(
        "--animation-style",
        choices=ANIMATION_STYLES,
        default="pulse_scan",
        help="Effet des images envoyées au panneau.",
    )
    parser.add_argument(
        "--animation-speed-ms",
        type=parse_animation_speed,
        metavar="40..1000",
        default=120,
        help="Durée d’une image animée en millisecondes.",
    )
    parser.add_argument(
        "--action",
        choices=(
            "power_on",
            "power_off",
            "brightness",
            "orientation",
            "test_pattern",
            "reconnect",
        ),
        help="Commande matérielle ponctuelle au lieu d’un affichage continu.",
    )
    parser.add_argument(
        "--orientation",
        type=int,
        choices=range(4),
        default=0,
        help="Valeur d’orientation du panneau (0 à 3).",
    )
    arguments = parser.parse_args()
    if not PANEL_MAC:
        parser.error("adresse BLE non configurée; définissez PANEL_MAC dans .env")
    display_mode = arguments.display
    if arguments.action is not None:
        if display_mode is not None or arguments.scene_file is not None:
            parser.error("--action ne peut pas être combiné avec un mode d’affichage")
        try:
            asyncio.run(
                execute_panel_action(
                    arguments.action,
                    arguments.brightness,
                    arguments.orientation,
                )
            )
        except KeyboardInterrupt:
            logger.info("Commande panneau interrompue.")
        raise SystemExit(0)

    if display_mode is None:
        print("Que voulez-vous afficher ?")
        print("  1. Horloge uniquement")
        print("  2. Membres Discord uniquement")
        print("  3. Abonnés TikTok uniquement")
        print("  4. Horloge et membres Discord")
        print("  5. Tout (horloge, Discord et TikTok)")
        print("  6. Scène personnalisée")
        try:
            choice = input("Votre choix [1-6] : ").strip()
        except KeyboardInterrupt:
            print()
            logger.info("Arrêt demandé.")
            raise SystemExit(0)
        except EOFError:
            parser.error(
                "choix nécessaire "
                "(utilisez --display clock|members|tiktok|both|all|scene)"
            )
        display_mode = {
            "1": "clock",
            "2": "members",
            "3": "tiktok",
            "4": "both",
            "5": "all",
            "6": "scene",
        }.get(choice)
        if display_mode is None:
            parser.error("choix invalide; utilisez un nombre de 1 à 6")

    scene_layers = None
    if display_mode == "scene":
        if arguments.scene_file is None:
            parser.error("--display scene nécessite --scene-file")
        try:
            scene_layers = load_scene(arguments.scene_file)
        except ValueError as error:
            parser.error(str(error))
    elif arguments.scene_file is not None:
        parser.error("--scene-file est réservé au mode --display scene")

    try:
        asyncio.run(
            main(
                display_mode,
                arguments.brightness,
                scene_layers,
                arguments.animation_style,
                arguments.animation_speed_ms,
            )
        )
    except KeyboardInterrupt:
        logger.info("Arrêt demandé; panneau déconnecté.")
