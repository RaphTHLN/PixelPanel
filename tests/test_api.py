"""Tests pour l’API locale HTTP POST /flash (panel.api)."""

import asyncio
import json
import socket
import urllib.error
import urllib.request
import pytest

from panel.api import start_flash_server


def find_free_port() -> int:
    """Trouve un port TCP libre sur l'interface locale."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_flash_api_valid_post() -> None:
    """Un appel POST /flash valide insère le message dans la file et renvoie 200."""
    async def _run() -> None:
        port = find_free_port()
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        server, _ = start_flash_server(port, queue, loop)

        try:
            url = f"http://127.0.0.1:{port}/flash"
            payload = json.dumps({"text": "Bravo BTC!", "color": "#ff0077", "duration": 10}).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                assert response.status == 200
                data = json.loads(response.read().decode("utf-8"))
                assert data["status"] == "ok"
                assert data["flash"]["text"] == "Bravo BTC!"

            item = await asyncio.wait_for(queue.get(), timeout=2.0)
            assert item["text"] == "Bravo BTC!"
            assert item["color"] == "#ff0077"
            assert item["duration"] == 10.0
        finally:
            server.shutdown()

    asyncio.run(_run())


def test_flash_api_404_not_found() -> None:
    """Une route inconnue renvoie 404."""
    async def _run() -> None:
        port = find_free_port()
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        server, _ = start_flash_server(port, queue, loop)

        try:
            url = f"http://127.0.0.1:{port}/autre_route"
            req = urllib.request.Request(
                url,
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(req, timeout=5)
            assert err.value.code == 404
        finally:
            server.shutdown()

    asyncio.run(_run())


@pytest.mark.parametrize(
    "bad_payload,expected_snippet",
    [
        (b"not json", "JSON invalide"),
        (json.dumps([]).encode(), "doit être un objet JSON"),
        (json.dumps({"color": "#00ff40"}).encode(), "Le champ « text » est requis"),
        (json.dumps({"text": ""}).encode(), "Le champ « text » est requis"),
        (json.dumps({"text": "A" * 41}).encode(), "ne doit pas dépasser 40"),
        (json.dumps({"text": "OK", "color": "red"}).encode(), "code hexadécimal"),
        (json.dumps({"text": "OK", "duration": 0}).encode(), "entre 1 et 60"),
        (json.dumps({"text": "OK", "duration": 100}).encode(), "entre 1 et 60"),
    ],
)
def test_flash_api_validation_errors(bad_payload: bytes, expected_snippet: str) -> None:
    """Les données non conformes déclenchent un 400 Bad Request."""
    async def _run() -> None:
        port = find_free_port()
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        server, _ = start_flash_server(port, queue, loop)

        try:
            url = f"http://127.0.0.1:{port}/flash"
            req = urllib.request.Request(
                url,
                data=bad_payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(req, timeout=5)
            assert err.value.code == 400
            error_body = json.loads(err.value.read().decode("utf-8"))
            assert expected_snippet in error_body["error"]
        finally:
            server.shutdown()

    asyncio.run(_run())
