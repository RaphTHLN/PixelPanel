# PixelPanel Studio

Application de bureau Tauri 2 pour piloter un panneau LED iPixel Color 64×16. Le moteur BLE, les compteurs Discord/TikTok, l'API locale et les scènes personnalisées sont propulsés par Python (`panel.py`).

![Aperçu de PixelPanel Studio](docs/screenshot.png)

## Prérequis

- Python 3.11 ou plus récent
- Node.js 20+ et npm
- Rust et Cargo (via rustup)
- Les dépendances système Tauri 2 pour votre distribution Linux (voir les [prérequis officiels](https://v2.tauri.app/start/prerequisites/))
- Contrôleur Bluetooth LE actif et accessible

## Installation et lancement en développement

```bash
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
npm ci
npm run tauri dev
```

Configurez l’adresse BLE locale (elle n’est pas versionnée) avant de lancer l’application :

```bash
cp .env.example .env
```

Remplacez ensuite la valeur `PANEL_MAC` dans `.env` par l’adresse de votre panneau. L’application Tauri et le service systemd lisent ce fichier.

Pour compiler l’application autonome :

```bash
npm run tauri build
```

Pour lancer uniquement le moteur Python en ligne de commande :

```bash
./venv/bin/python panel.py --help
```

---

## Utilisation de l'application compilée

L'application Tauri compilée peut être déplacée et exécutée depuis n'importe quel dossier :

1. **Dossier de configuration** : les fichiers `scene.json` et `.env` sont stockés dans le dossier utilisateur standard géré par l'OS (`~/.config/fr.breakthecode.panel` sous Linux). S'ils n'existent pas au premier démarrage, ils sont automatiquement initialisés depuis les modèles du projet.
2. **Chemin de l'interpréteur Python** :
   - Par défaut, l'application recherche le virtualenv local `venv/bin/python`, puis `python3` dans le `PATH`.
   - Vous pouvez forcer un exécutable Python spécifique en définissant la variable d’environnement `PIXELPANEL_PYTHON=/chemin/vers/python` ou en renseignant la clé `python_path` dans `~/.config/fr.breakthecode.panel/config.json`.
3. **Chemin du script moteur** :
   - Détecté automatiquement à côté du binaire ou dans les ressources de l'application.
   - Peut être surchargé avec la variable `PIXELPANEL_SCRIPT=/chemin/vers/panel.py`.

---

## API locale HTTP (`POST /flash`)

PixelPanel Studio intègre une API HTTP locale optionnelle (`--api-port`, bind exclusif sur `127.0.0.1`) permettant de déclencher des messages d'alerte prioritaires depuis n8n, Home Assistant ou un bot Discord.

Pour démarrer le panneau avec l'API sur le port 8080 :

```bash
./venv/bin/python panel.py --display clock --api-port 8080
```

Pour déclencher un message flash instantané :

```bash
curl -X POST http://127.0.0.1:8080/flash \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Nouvel abonné !",
    "color": "#00ff40",
    "duration": 5
  }'
```

Le message s'affiche immédiatement sur la matrice LED pendant la durée spécifiée (en secondes), puis le cycle d'affichage normal reprend. Un texte trop large pour la matrice défile, au moins une fois en entier.

---

## Dépannage Bluetooth LE (BLE)

Si la connexion au panneau LED iPixel Color échoue ou se déconnecte :

1. **Vérifier l'état de l'adaptateur Bluetooth local** :
   ```bash
   bluetoothctl show
   ```
   L'adaptateur doit être `Powered: yes`. S'il est éteint, activez-le avec :
   ```bash
   bluetoothctl power on
   ```

2. **Permissions d'accès Bluetooth sous Linux** :
   L'accès aux interfaces BLE brutes sans privilèges administrateur nécessite que votre utilisateur appartienne au groupe approprié (`bluetooth` ou `netdev` selon les distributions) ou que les capacités réseau soient attribuées à Python :
   ```bash
   sudo setcap 'cap_net_raw,cap_net_admin+eip' $(readlink -f ./venv/bin/python)
   ```

3. **Conflit de connexion (client unique)** :
   Le panneau LED iPixel Color n'accepte qu'**un seul client BLE à la fois**. Si votre smartphone (application iPixel) ou un service d'arrière-plan (`systemctl status pixelpanel.service`) est déjà connecté, l'application ne pourra pas s'y associer. Déconnectez les autres appareils avant de démarrer PixelPanel Studio.

4. **Portée et redémarrage du panneau** :
   - Assurez-vous que le panneau est à moins de 5 mètres de l'antenne Bluetooth.
   - En cas de gel du contrôleur interne de la matrice, débranchez son alimentation USB pendant 5 secondes puis rebranchez-la.
   - Lancez une reconnexion depuis le bouton dédié dans l'interface ou avec :
     ```bash
     ./venv/bin/python panel.py --action reconnect
     ```

---

## Licence

Distribué sous licence MIT. Voir [LICENSE](LICENSE) pour plus de détails.
