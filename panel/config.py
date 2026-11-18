"""Configuration et constantes pour PixelPanel Studio."""

import logging
import os
from pathlib import Path

import pypixelcolor

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_panel_mac() -> str:
    """Lit l’adresse BLE depuis l’environnement ou le fichier local .env."""
    address = os.environ.get("PANEL_MAC", "").strip()
    if address:
        return address
    candidates = [Path.cwd() / ".env", PROJECT_ROOT / ".env"]
    config_dir_env = os.environ.get("PIXELPANEL_CONFIG_DIR")
    if config_dir_env:
        candidates.insert(0, Path(config_dir_env) / ".env")
    for candidate in candidates:
        if candidate.is_file():
            try:
                lines = candidate.read_text(encoding="utf-8").splitlines()
                for line in lines:
                    key, separator, value = line.partition("=")
                    if separator and key.strip() == "PANEL_MAC":
                        mac = value.strip().strip("\"'")
                        if mac:
                            return mac
            except OSError:
                pass
    return ""


PANEL_MAC = load_panel_mac()
INVITE_CODE = "breakthecode"
TIKTOK_USERNAME = "gabrielleintech"
TIKTOK_URL = f"https://www.tiktok.com/@{TIKTOK_USERNAME}"
LOGO_PATH = PROJECT_ROOT / "BTC.png"
if not LOGO_PATH.is_file():
    LOGO_PATH = Path("BTC.png")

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
from panel.schema import ANIMATION_STYLES, SCENE_LAYER_TYPES

DISCORD_URL = f"https://discord.com/api/v10/invites/{INVITE_CODE}?with_counts=true"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("breakthecode-panel")
