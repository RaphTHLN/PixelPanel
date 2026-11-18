"""Serveur HTTP local optionnel pour déclencher des messages flash."""

import asyncio
import json
import logging
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

logger = logging.getLogger("panel.api")
HEX_COLOR_REGEX = re.compile(r"^#[0-9a-fA-F]{6}$")


class FlashRequestHandler(BaseHTTPRequestHandler):
    """Handler HTTP pour la route POST /flash."""

    server: "FlashServer"

    def do_POST(self) -> None:
        """Traite les requêtes POST."""
        if self.path != "/flash":
            self._send_json(404, {"error": "Not Found"})
            return

        content_length_str = self.headers.get("Content-Length")
        if not content_length_str:
            self._send_json(400, {"error": "En-tête Content-Length manquant."})
            return

        try:
            content_length = int(content_length_str)
            raw_body = self.rfile.read(content_length)
            data = json.loads(raw_body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as err:
            self._send_json(400, {"error": f"Corps JSON invalide : {err}"})
            return

        if not isinstance(data, dict):
            self._send_json(400, {"error": "Le corps doit être un objet JSON."})
            return

        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            self._send_json(400, {"error": "Le champ « text » est requis et non vide."})
            return
        if len(text) > 40:
            self._send_json(400, {"error": "Le champ « text » ne doit pas dépasser 40 caractères."})
            return

        color = data.get("color", "#00ff40")
        if not isinstance(color, str) or not HEX_COLOR_REGEX.match(color):
            self._send_json(400, {"error": "Le champ « color » doit être un code hexadécimal (#RRGGBB)."})
            return

        duration = data.get("duration", 5)
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not (1 <= duration <= 60):
            self._send_json(400, {"error": "Le champ « duration » doit être un nombre entre 1 et 60 secondes."})
            return

        flash_payload = {
            "text": text.strip(),
            "color": color,
            "duration": float(duration),
        }

        # Transmettre à la boucle asyncio
        try:
            self.server.event_loop.call_soon_threadsafe(
                self.server.flash_queue.put_nowait, flash_payload
            )
            self._send_json(
                200,
                {
                    "status": "ok",
                    "message": "Message flash planifié.",
                    "flash": flash_payload,
                },
            )
        except Exception as err:
            logger.error("Impossible d’insérer le flash dans la file : %s", err)
            self._send_json(500, {"error": "Erreur interne lors de la planification."})

    def _send_json(self, status_code: int, data: dict[str, Any]) -> None:
        """Envoie une réponse JSON avec les en-têtes appropriés."""
        response_bytes = (json.dumps(data) + "\n").encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response_bytes)))
        self.end_headers()
        self.wfile.write(response_bytes)

    def log_message(self, format: str, *args: Any) -> None:
        """Redirige les logs HTTP vers le logger sans polluer stdout."""
        logger.debug(format, *args)


class FlashServer(ThreadingHTTPServer):
    """Serveur HTTP étendu avec accès à la file asyncio et à l'event loop."""

    def __init__(
        self,
        server_address: tuple[str, int],
        flash_queue: asyncio.Queue[dict[str, Any]],
        event_loop: asyncio.AbstractEventLoop,
    ) -> None:
        super().__init__(server_address, FlashRequestHandler)
        self.flash_queue = flash_queue
        self.event_loop = event_loop


def start_flash_server(
    port: int,
    flash_queue: asyncio.Queue[dict[str, Any]],
    event_loop: asyncio.AbstractEventLoop,
) -> tuple[FlashServer, threading.Thread]:
    """Démarre le serveur HTTP local lié uniquement à 127.0.0.1."""
    server = FlashServer(("127.0.0.1", port), flash_queue, event_loop)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info("API locale flash active sur http://127.0.0.1:%d/flash", port)
    return server, thread
