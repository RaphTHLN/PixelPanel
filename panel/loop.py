"""Boucles d’affichage data-driven pour le panneau iPixel Color."""

import asyncio
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Coroutine, Literal

import requests

from panel.api import start_flash_server
from panel.ble import PanelConnection
from panel.config import (
    CLOCK_DURATION,
    CLOCK_STYLE,
    COUNTER_DURATION,
    PANEL_MAC,
    REFRESH_INTERVAL,
    TIKTOK_REFRESH_INTERVAL,
    TIKTOK_USERNAME,
    logger,
)
from panel.events import emit
from panel.render import (
    create_image_animation,
    create_member_image,
    encode_gif_hex,
    generate_animation_frames,
    image_to_base64_png,
    render_clock_image,
    render_flash_frames,
    render_scene,
)
from panel.sources import (
    DiscordRateLimitedError,
    fetch_member_count,
    fetch_tiktok_follower_count,
)


@dataclass
class DisplayContext:
    """État d'exécution partagé pour les boucles d'affichage."""

    connection: PanelConnection
    animation_style: str = "pulse_scan"
    animation_speed_ms: int = 120
    preview_stream: bool = False
    scene_layers: list[dict[str, object]] | None = None
    cached_count: int | None = None
    cached_presence_count: int | None = None
    cached_tiktok_count: int | None = None
    tiktok_stale: bool = False
    previous_displayed_counts: dict[str, int | None] = field(
        default_factory=lambda: {"members": None, "tiktok": None}
    )
    next_refresh_at: float = 0.0
    next_tiktok_refresh_at: float = 0.0


@dataclass
class DisplayStep:
    """Étape élémentaire d'un cycle d'affichage."""

    name: str
    action: Callable[[DisplayContext], Coroutine[Any, Any, None]]
    fixed_sleep: float | None = None
    timed_duration: float | None = None
    wait_refresh_type: str | None = None


async def refresh_discord(ctx: DisplayContext) -> int | None:
    """Met à jour le compteur Discord en respectant le rate limit."""
    now = time.monotonic()
    if now < ctx.next_refresh_at:
        return ctx.cached_count

    ctx.next_refresh_at = now + REFRESH_INTERVAL
    try:
        ctx.cached_count, ctx.cached_presence_count = await asyncio.to_thread(
            fetch_member_count
        )
        mem = f"{ctx.cached_count:,}".replace(",", " ")
        pres = (
            f"{ctx.cached_presence_count:,}".replace(",", " ")
            if ctx.cached_presence_count is not None
            else "présence inconnue"
        )
        logger.info("Discord: %s membres approximatifs, %s présents.", mem, pres)
        online_str = pres if ctx.cached_presence_count is not None else "----"
        emit("counts", members=mem, online=online_str)
    except DiscordRateLimitedError as error:
        logger.warning(
            "Discord limite les requêtes; conservation du compteur connu."
        )
        if error.retry_after is not None:
            ctx.next_refresh_at = max(
                ctx.next_refresh_at, time.monotonic() + error.retry_after
            )
    except (requests.RequestException, ValueError, TypeError) as error:
        logger.warning(
            "Échec de la mise à jour Discord (%s); conservation de la dernière valeur.",
            error,
        )
    return ctx.cached_count


async def refresh_tiktok(ctx: DisplayContext) -> int | None:
    """Met à jour le compteur TikTok en respectant l'intervalle."""
    now = time.monotonic()
    if now < ctx.next_tiktok_refresh_at:
        return ctx.cached_tiktok_count

    ctx.next_tiktok_refresh_at = now + TIKTOK_REFRESH_INTERVAL
    try:
        ctx.cached_tiktok_count = await asyncio.to_thread(
            fetch_tiktok_follower_count
        )
        ctx.tiktok_stale = False
        tiktok_str = f"{ctx.cached_tiktok_count:,}".replace(",", " ")
        logger.info("TikTok @%s : %s abonnés.", TIKTOK_USERNAME, tiktok_str)
        emit("counts", tiktok=tiktok_str)
    except (requests.RequestException, ValueError, TypeError) as error:
        logger.warning(
            "Échec de la mise à jour TikTok (%s); source marquée comme périmée (N/A).",
            error,
        )
        ctx.cached_tiktok_count = None
        ctx.tiktok_stale = True
        emit("source_stale", source="tiktok", error=str(error))
        emit("counts", tiktok="N/A")
    return ctx.cached_tiktok_count


async def show_clock(ctx: DisplayContext) -> None:
    """Affiche le mode horloge native du panneau."""
    emit("show", scene="clock")
    if ctx.preview_stream:
        clock_img = render_clock_image()
        emit("frame", scene="clock", image=image_to_base64_png(clock_img))
    logger.info("Affichage de l’horloge.")
    await ctx.connection.run(
        lambda: ctx.connection.client.set_clock_mode(
            style=CLOCK_STYLE, show_date=False, format_24=True
        ),
        "Mode horloge",
    )


async def show_counter(
    ctx: DisplayContext, count: int | str, platform: Literal["members", "tiktok"]
) -> None:
    """Envoie l’animation GIF du compteur au panneau."""
    source = "Discord" if platform == "members" else "TikTok"
    emit("show", scene=platform, value=str(count))
    base_img = create_member_image(count, platform)
    if ctx.preview_stream:
        frames = generate_animation_frames(base_img, ctx.animation_style)
        frames_b64 = [image_to_base64_png(f) for f in frames]
        emit(
            "frame",
            scene=platform,
            value=str(count),
            image=frames_b64[0],
            frames=frames_b64,
            duration_ms=ctx.animation_speed_ms,
        )
    logger.info("Affichage du compteur %s: %s.", source, count)
    gif_hex = create_image_animation(
        base_img, ctx.animation_style, ctx.animation_speed_ms
    )
    await ctx.connection.run(
        lambda: ctx.connection.client.send_image_hex(
            hex_string=gif_hex,
            file_extension=".gif",
            resize_method="fit",
        ),
        "Image du compteur",
    )


async def display_counter(
    ctx: DisplayContext, platform: Literal["members", "tiktok"], count: int | None
) -> None:
    """Affiche un compteur avec indication visuelle de variation si nécessaire."""
    previous_count = ctx.previous_displayed_counts[platform]
    if count is not None and previous_count is not None:
        delta = count - previous_count
        if delta:
            accent = f"+{delta}" if delta > 0 else str(delta)
            await show_counter(ctx, accent, platform)
            await asyncio.sleep(1.5)

    await show_counter(ctx, count if count is not None else "N/A", platform)
    if count is not None:
        ctx.previous_displayed_counts[platform] = count


async def step_clock(ctx: DisplayContext) -> None:
    """Étape : horloge."""
    await show_clock(ctx)


async def step_members(ctx: DisplayContext) -> None:
    """Étape : compteur de membres Discord."""
    count = await refresh_discord(ctx)
    await display_counter(ctx, "members", count)


async def step_tiktok(ctx: DisplayContext) -> None:
    """Étape : compteur d'abonnés TikTok."""
    count = await refresh_tiktok(ctx)
    if ctx.tiktok_stale or count is None:
        await show_counter(ctx, "N/A", "tiktok")
    else:
        await display_counter(ctx, "tiktok", count)


async def step_scene(ctx: DisplayContext) -> None:
    """Étape : scène personnalisée avec rafraîchissement des valeurs."""
    if not ctx.scene_layers:
        raise ValueError("Aucun calque défini pour la scène personnalisée.")
    await refresh_discord(ctx)
    await refresh_tiktok(ctx)
    values = {
        "clock": datetime.now().strftime("%H:%M"),
        "discord_members": f"{ctx.cached_count:,}".replace(",", " ") if ctx.cached_count is not None else "----",
        "discord_online": f"{ctx.cached_presence_count:,}".replace(",", " ") if ctx.cached_presence_count is not None else "----",
        "tiktok_followers": f"{ctx.cached_tiktok_count:,}".replace(",", " ") if ctx.cached_tiktok_count is not None else "N/A",
    }
    scene_image = render_scene(ctx.scene_layers, values)
    emit("show", scene="scene")
    if ctx.preview_stream:
        frames = generate_animation_frames(scene_image, ctx.animation_style)
        frames_b64 = [image_to_base64_png(f) for f in frames]
        emit(
            "frame",
            scene="scene",
            image=frames_b64[0],
            frames=frames_b64,
            duration_ms=ctx.animation_speed_ms,
        )
    scene_gif = create_image_animation(
        scene_image, ctx.animation_style, ctx.animation_speed_ms
    )
    logger.info("Affichage de la scène personnalisée.")
    await ctx.connection.run(
        lambda: ctx.connection.client.send_image_hex(
            hex_string=scene_gif,
            file_extension=".gif",
            resize_method="fit",
        ),
        "Scène personnalisée",
    )


async def display_flash(
    ctx: DisplayContext,
    flash: dict[str, Any],
    stop_event: asyncio.Event,
) -> None:
    """Affiche un message flash prioritaire sur le panneau."""
    text = flash["text"]
    color = flash.get("color", "#00ff40")
    duration = float(flash.get("duration", 5))

    emit("show", scene="flash", value=text)
    frames = render_flash_frames(text, color, ctx.animation_style)
    # Un texte qui défile est montré au moins une fois en entier.
    duration = max(duration, len(frames) * ctx.animation_speed_ms / 1000)
    if ctx.preview_stream:
        frames_b64 = [image_to_base64_png(f) for f in frames]
        emit(
            "frame",
            scene="flash",
            value=text,
            image=frames_b64[0],
            frames=frames_b64,
            duration_ms=ctx.animation_speed_ms,
        )
    logger.info("Affichage du message flash : '%s' (durée: %ss).", text, duration)
    gif_hex = encode_gif_hex(frames, ctx.animation_speed_ms)
    await ctx.connection.run(
        lambda: ctx.connection.client.send_image_hex(
            hex_string=gif_hex,
            file_extension=".gif",
            resize_method="fit",
        ),
        f"Message flash: {text}",
    )
    await cancellable_sleep(duration, stop_event)


def listen_stdin(stop_event: asyncio.Event) -> None:
    """Surveille stdin pour détecter une commande 'stop' ou la fermeture du pipe."""
    loop = asyncio.get_running_loop()

    def read() -> None:
        try:
            pending = b""
            while chunk := os.read(0, 1024):
                *lines, pending = (pending + chunk).split(b"\n")
                if any(line.strip().lower() == b"stop" for line in lines):
                    logger.info("Commande « stop » reçue sur stdin.")
                    break
            else:
                logger.info("Pipe stdin fermé, demande d’arrêt.")
            loop.call_soon_threadsafe(stop_event.set)
        except (OSError, RuntimeError) as err:
            logger.debug("Fin de lecture stdin : %s", err)

    # Thread démon : une lecture en attente ne doit pas empêcher le processus de quitter.
    threading.Thread(target=read, daemon=True).start()


async def cancellable_sleep(
    duration: float,
    stop_event: asyncio.Event,
    flash_queue: asyncio.Queue[dict[str, Any]] | None = None,
) -> bool:
    """Attend la durée demandée, interrompu immédiatement si stop_event ou flash."""
    if duration <= 0 or stop_event.is_set():
        return stop_event.is_set()

    tasks: list[asyncio.Task[Any]] = [asyncio.create_task(stop_event.wait())]
    flash_task: asyncio.Task[Any] | None = None
    if flash_queue is not None:
        flash_task = asyncio.create_task(flash_queue.get())
        tasks.append(flash_task)

    done, pending = await asyncio.wait(
        tasks,
        timeout=duration,
        return_when=asyncio.FIRST_COMPLETED,
    )
    for task in pending:
        task.cancel()

    if flash_task and flash_task in done:
        try:
            flash_item = flash_task.result()
            flash_queue.put_nowait(flash_item)
        except Exception:
            pass
        return True

    return stop_event.is_set()


def build_pipeline(
    display_mode: str, scene_layers: list[dict[str, object]] | None = None
) -> list[DisplayStep]:
    """Construit la liste data-driven des étapes selon le mode choisi."""
    if display_mode == "clock":
        return [DisplayStep("clock", step_clock, fixed_sleep=CLOCK_DURATION)]
    if display_mode == "members":
        return [DisplayStep("members", step_members, wait_refresh_type="members")]
    if display_mode == "tiktok":
        return [DisplayStep("tiktok", step_tiktok, wait_refresh_type="tiktok")]
    if display_mode == "scene":
        if not scene_layers:
            raise ValueError("Aucun calque défini pour la scène personnalisée.")
        return [DisplayStep("scene", step_scene, fixed_sleep=REFRESH_INTERVAL)]
    if display_mode == "both":
        return [
            DisplayStep("clock", step_clock, fixed_sleep=CLOCK_DURATION),
            DisplayStep("members", step_members, timed_duration=COUNTER_DURATION),
        ]
    if display_mode == "all":
        return [
            DisplayStep("clock", step_clock, fixed_sleep=CLOCK_DURATION),
            DisplayStep("members", step_members, timed_duration=COUNTER_DURATION),
            DisplayStep("tiktok", step_tiktok, timed_duration=COUNTER_DURATION),
        ]
    raise ValueError(f"Mode d'affichage inconnu : {display_mode}")


async def execute_step(
    ctx: DisplayContext,
    step: DisplayStep,
    stop_event: asyncio.Event,
    flash_queue: asyncio.Queue[dict[str, Any]] | None = None,
) -> None:
    """Exécute une étape et applique sa temporisation interruptible."""
    if stop_event.is_set():
        return
    start_time = time.monotonic()
    await step.action(ctx)
    if stop_event.is_set():
        return

    sleep_duration = 0.0
    if step.fixed_sleep is not None:
        sleep_duration = step.fixed_sleep
    elif step.timed_duration is not None:
        elapsed = time.monotonic() - start_time
        sleep_duration = max(0.0, step.timed_duration - elapsed)
    elif step.wait_refresh_type == "members":
        sleep_duration = max(0.0, ctx.next_refresh_at - time.monotonic())
    elif step.wait_refresh_type == "tiktok":
        sleep_duration = max(0.0, ctx.next_tiktok_refresh_at - time.monotonic())

    if sleep_duration > 0:
        await cancellable_sleep(sleep_duration, stop_event, flash_queue)


async def run_display_loop(
    display_mode: str,
    brightness: int,
    scene_layers: list[dict[str, object]] | None = None,
    animation_style: str = "pulse_scan",
    animation_speed_ms: int = 120,
    mac: str = PANEL_MAC,
    preview_stream: bool = False,
    api_port: int | None = None,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Boucle principale jouant les étapes du mode choisi avec écoute d’arrêt et API flash."""
    if stop_event is None:
        stop_event = asyncio.Event()

    flash_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    http_server = None
    if api_port is not None:
        http_server, _ = start_flash_server(
            api_port, flash_queue, asyncio.get_running_loop()
        )

    listen_stdin(stop_event)

    connection = PanelConnection(mac=mac, brightness=brightness)
    ctx = DisplayContext(
        connection=connection,
        animation_style=animation_style,
        animation_speed_ms=animation_speed_ms,
        scene_layers=scene_layers,
        preview_stream=preview_stream,
    )
    pipeline = build_pipeline(display_mode, scene_layers)

    try:
        while not stop_event.is_set():
            # Traiter les éventuels messages flash en attente
            while not flash_queue.empty() and not stop_event.is_set():
                flash_msg = await flash_queue.get()
                await display_flash(ctx, flash_msg, stop_event)

            for step in pipeline:
                if stop_event.is_set():
                    break
                # Vérifier si un message flash est arrivé avant l'étape
                while not flash_queue.empty() and not stop_event.is_set():
                    flash_msg = await flash_queue.get()
                    await display_flash(ctx, flash_msg, stop_event)

                await execute_step(ctx, step, stop_event, flash_queue)
    finally:
        if http_server is not None:
            logger.info("Arrêt du serveur HTTP API flash...")
            http_server.shutdown()
        if connection.connected:
            logger.info("Déconnexion du panneau...")
            await connection.disconnect()
