# PixelPanel Studio

Application de bureau Tauri 2 pour piloter un panneau iPixel Color 64×16. Son
interface PixelPanel Studio est développée pour BreakTheCode. Le moteur BLE,
les compteurs Discord/TikTok et les scènes sont gérés par `panel.py`.

## Prérequis

- Python 3.11 ou plus récent
- Node.js et npm
- Rust via rustup
- Les dépendances système Tauri 2 pour votre distribution (voir les
  [prérequis officiels](https://v2.tauri.app/start/prerequisites/))
- Bluetooth LE actif et accessible pour piloter le panneau

## Installation et lancement

```bash
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
npm ci
npm run tauri dev
```

Configurez l’adresse BLE locale (elle n’est pas versionnée) avant de lancer
l’application :

```bash
cp .env.example .env
```

Remplacez ensuite la valeur `PANEL_MAC` dans `.env` par l’adresse de votre
panneau. L’application Tauri et le service systemd lisent ce fichier.

Pour compiler l’application :

```bash
npm run tauri build
```

Pour lancer uniquement le moteur Python :

```bash
./venv/bin/python panel.py --help
```

Les commandes matérielles ne sont exécutées qu’après une action explicite dans
l’interface. Un seul client BLE doit piloter le panneau à la fois : arrêtez
l’application avant de démarrer le service systemd.
