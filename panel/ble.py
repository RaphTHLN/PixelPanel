"""Gestion de la connexion BLE avec le panneau iPixel Color."""

import asyncio
from typing import Any, Callable, Coroutine

from pypixelcolor import AsyncClient

from panel.config import BRIGHTNESS, INITIAL_BACKOFF, MAX_BACKOFF, PANEL_MAC, logger
from panel.events import emit
from panel.render import (
    create_test_pattern_hex,
    create_test_pattern_image,
    image_to_base64_png,
)


class PanelConnection:
    """Gère la connexion BLE avec reconnexion et backoff exponentiel."""

    def __init__(
        self,
        mac: str = PANEL_MAC,
        brightness: int = BRIGHTNESS,
        initial_backoff: float = INITIAL_BACKOFF,
        max_backoff: float = MAX_BACKOFF,
    ) -> None:
        self.mac = mac
        self.brightness = brightness
        self.initial_backoff = initial_backoff
        self.max_backoff = max_backoff
        self.client: AsyncClient = AsyncClient(self.mac)
        self.connected: bool = False

    async def connect(self) -> None:
        """Connecte le client BLE et applique la luminosité par défaut."""
        if self.connected:
            return
        emit("status", state="connecting")
        logger.info("Connexion BLE à %s...", self.mac)
        await self.client.connect()
        self.connected = True
        emit("status", state="connected")
        logger.info("Panneau connecté.")
        await self.client.set_brightness(self.brightness)

    async def disconnect(self) -> None:
        """Déconnecte le client BLE proprement."""
        if not self.connected:
            return
        try:
            await self.client.disconnect()
        except Exception as error:
            logger.warning("Déconnexion BLE: %s", error)
        finally:
            self.connected = False
            emit("status", state="offline")

    async def run(
        self,
        action: Callable[[], Coroutine[Any, Any, Any]],
        description: str,
    ) -> Any:
        """Exécute une opération BLE avec reconnexion et backoff exponentiel."""
        delay = self.initial_backoff
        while True:
            try:
                if not self.connected:
                    await self.connect()
                return await action()
            except Exception as error:
                logger.error("%s impossible: %s", description, error)
                await self.disconnect()
                self.client = AsyncClient(self.mac)
                emit("status", state="reconnecting")
                logger.warning("Nouvelle tentative BLE dans %s s.", delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, self.max_backoff)

    async def _dispatch_action(
        self, action: str, brightness: int, orientation: int
    ) -> None:
        """Achemine l'action vers la méthode correspondante du client."""
        if action == "power_on":
            await self.client.set_power(True)
            await self.client.set_brightness(brightness)
        elif action == "power_off":
            await self.client.set_power(False)
        elif action == "brightness":
            await self.client.set_brightness(brightness)
        elif action == "orientation":
            await self.client.set_orientation(orientation)
        elif action == "test_pattern":
            logger.info("Affichage du motif de test.")
            emit("show", scene="test_pattern")
            pattern_img = create_test_pattern_image()
            emit(
                "frame",
                scene="test_pattern",
                image=image_to_base64_png(pattern_img),
            )
            await self.client.send_image_hex(
                hex_string=create_test_pattern_hex(),
                file_extension=".png",
                resize_method="fit",
            )
        elif action == "reconnect":
            info = self.client.get_device_info()
            logger.info("BLE opérationnel : %s.", info)
        else:
            raise ValueError(f"Action panneau inconnue : {action}")

    async def execute_action(
        self, action: str, brightness: int, orientation: int
    ) -> None:
        """Exécute une commande matérielle ponctuelle."""
        self.brightness = brightness
        try:
            emit("status", state="connecting")
            logger.info("Connexion BLE pour l’action « %s ».", action)
            await self.client.connect()
            self.connected = True
            emit("status", state="connected")
            logger.info("Panneau connecté.")
            await self._dispatch_action(action, brightness, orientation)
            emit("action_done", action=action)
            logger.info("Action « %s » terminée.", action)
        finally:
            if self.connected:
                try:
                    await self.client.disconnect()
                except Exception as error:
                    logger.warning("Déconnexion après commande : %s", error)
                finally:
                    self.connected = False
                    emit("status", state="offline")


async def execute_panel_action(
    action: str,
    brightness: int,
    orientation: int,
    mac: str = PANEL_MAC,
) -> None:
    """Exécute une commande ponctuelle demandée explicitement depuis l’interface."""
    connection = PanelConnection(mac, brightness=brightness)
    await connection.execute_action(action, brightness, orientation)
