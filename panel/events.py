"""Émission d'événements structurés pour l'interface PixelPanel Studio."""

import json
import sys
from typing import Any

EVENT_PREFIX = "@@EVENT "


def emit(event: str, **data: Any) -> None:
    """Écrit une ligne d'événement JSON sur stdout préfixée par @@EVENT."""
    payload = {"event": event, **data}
    line = f"{EVENT_PREFIX}{json.dumps(payload, ensure_ascii=False)}\n"
    sys.stdout.write(line)
    sys.stdout.flush()
