"""Validation JSON Schema et définitions dérivées pour PixelPanel Studio."""

import functools
import json
from pathlib import Path
from typing import Any

import jsonschema

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = PROJECT_ROOT / "schema" / "scene.schema.json"


@functools.lru_cache(maxsize=1)
def load_scene_schema() -> dict[str, Any]:
    """Charge le schéma JSON de la scène depuis schema/scene.schema.json."""
    if not SCHEMA_PATH.is_file():
        fallback = Path("schema/scene.schema.json")
        if fallback.is_file():
            return json.loads(fallback.read_text(encoding="utf-8"))
        raise FileNotFoundError(f"Schéma introuvable : {SCHEMA_PATH}")
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


_SCHEMA = load_scene_schema()
SCENE_LAYER_TYPES = tuple(_SCHEMA["definitions"]["layerTypes"]["enum"])
ANIMATION_STYLES = tuple(_SCHEMA["definitions"]["animationStyles"]["enum"])


def validate_scene_dict(data: Any) -> None:
    """Valide un document de scène complet (contenant 'layers') avec jsonschema."""
    if not isinstance(data, dict):
        raise ValueError("La scène doit être un objet JSON.")
    try:
        jsonschema.validate(instance=data, schema=_SCHEMA)
    except jsonschema.ValidationError as err:
        path = " -> ".join(str(elem) for elem in err.path) if err.path else "racine"
        raise ValueError(
            f"Validation de scène échouée ({path}) : {err.message}"
        ) from err


def validate_scene_layers(layers: Any) -> None:
    """Valide une liste de calques en l'encapsulant dans un document temporaire."""
    if not isinstance(layers, list):
        raise ValueError("Les calques doivent être fournis sous forme de liste.")
    doc = {"layers": layers}
    validate_scene_dict(doc)
