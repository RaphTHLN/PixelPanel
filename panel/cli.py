"""Interface en ligne de commande pour PixelPanel Studio."""

import argparse
import asyncio
from pathlib import Path

from panel.ble import execute_panel_action
from panel.config import (
    ANIMATION_STYLES,
    BRIGHTNESS,
    PANEL_MAC,
    logger,
)
from panel.loop import run_display_loop
from panel.render import load_scene


def parse_brightness(value: str) -> int:
    """Valide la luminosité fournie en option de commande."""
    try:
        level = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("la luminosité doit être un entier") from error
    if not 0 <= level <= 100:
        raise argparse.ArgumentTypeError(
            "la luminosité doit être comprise entre 0 et 100"
        )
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


def build_parser() -> argparse.ArgumentParser:
    """Construit l'analyseur d'arguments en ligne de commande."""
    parser = argparse.ArgumentParser(
        prog="panel.py",
        description="Horloge et compteur de membres BreakTheCode pour un panneau iPixel Color.",
    )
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
    return parser


def prompt_display_mode(parser: argparse.ArgumentParser) -> str:
    """Affiche le menu interactif lorsque aucun mode n'est passé en argument."""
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
    return display_mode


def handle_action_arg(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    """Traite et exécute une action matérielle passée en paramètre."""
    if args.display is not None or args.scene_file is not None:
        parser.error("--action ne peut pas être combiné avec un mode d’affichage")
    try:
        asyncio.run(
            execute_panel_action(
                args.action,
                args.brightness,
                args.orientation,
            )
        )
    except KeyboardInterrupt:
        logger.info("Commande panneau interrompue.")
    raise SystemExit(0)


def resolve_scene_layers(
    parser: argparse.ArgumentParser,
    display_mode: str,
    scene_file: Path | None,
) -> list[dict[str, object]] | None:
    """Valide et charge les calques si le mode scène est sélectionné."""
    if display_mode == "scene":
        if scene_file is None:
            parser.error("--display scene nécessite --scene-file")
        try:
            return load_scene(scene_file)
        except ValueError as error:
            parser.error(str(error))
    elif scene_file is not None:
        parser.error("--scene-file est réservé au mode --display scene")
    return None


def main(argv: list[str] | None = None) -> None:
    """Point d'entrée principal de l'application en ligne de commande."""
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if not PANEL_MAC:
        parser.error("adresse BLE non configurée; définissez PANEL_MAC dans .env")
    if arguments.action is not None:
        handle_action_arg(parser, arguments)

    display_mode = arguments.display or prompt_display_mode(parser)
    scene_layers = resolve_scene_layers(
        parser, display_mode, arguments.scene_file
    )

    try:
        asyncio.run(
            run_display_loop(
                display_mode,
                arguments.brightness,
                scene_layers,
                arguments.animation_style,
                arguments.animation_speed_ms,
            )
        )
    except KeyboardInterrupt:
        logger.info("Arrêt demandé; panneau déconnecté.")
