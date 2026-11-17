# Contrat d’événements PixelPanel Studio

Ce document spécifie le protocole de communication inter-processus entre le moteur Python (`panel.py`), le backend Tauri en Rust (`src-tauri/src/lib.rs`) et l'interface utilisateur web (`src/main.js`).

---

## 1. Principe de transport

Le moteur Python communique avec le frontend Tauri via la sortie standard (`stdout`).
Pour distinguer les logs informatifs des événements structurés destinés à l'état de l'interface :

1. **Logs normaux** : écris sur `stdout` ou `stderr` sans préfixe particulier. Ils sont capturés par Tauri et retransmis à l'interface sous l'événement Tauri `panel-log` pour affichage dans le journal d'activité.
2. **Événements structurés** : émis sur `stdout` sous la forme d'une ligne unique préfixée par `@@EVENT ` suivie d'un objet JSON encodé en UTF-8 :
   ```
   @@EVENT {"event":"<nom_evenement>", ...}\n
   ```

Tauri intercepte ce préfixe dans `forward_output`, extrait et désérialise le JSON, puis émet un événement Tauri nommé `panel-event`.

---

## 2. Types d’événements

Chaque événement possède obligatoirement le champ `"event": "<type>"`.

### 2.1 `status`
Indique l’état de la connexion Bluetooth LE entre le moteur et le panneau LED.

```json
{
  "event": "status",
  "state": "connecting" | "connected" | "reconnecting" | "offline"
}
```

- `"connecting"` : tentative de connexion initiale au panneau BLE.
- `"connected"` : connexion établie avec succès.
- `"reconnecting"` : perte de liaison et tentative de reconnexion avec backoff exponentiel.
- `"offline"` : panneau déconnecté (arrêt normal ou fin d’une commande matérielle).

### 2.2 `counts`
Transmet les compteurs publics mis à jour depuis les APIs externes.

```json
{
  "event": "counts",
  "members": "12 450",
  "online": "1 320",
  "tiktok": "85 200"
}
```

*Note : tous les champs de compteurs sont optionnels et ne sont renseignés que lorsqu'ils sont rafraîchis.*

### 2.3 `show`
Signale le début d’affichage d’un contenu sur le panneau pour synchroniser la simulation canvas.

```json
{
  "event": "show",
  "scene": "clock" | "members" | "tiktok" | "scene" | "test_pattern",
  "value": "12 450"
}
```

- `scene` : nom de la scène affichée.
- `value` *(optionnel)* : valeur affichée pour les compteurs (ex. total ou variation `+5`).

### 2.4 `action_done`
Signale l’achèvement d’une commande matérielle ponctuelle (allumage, extinction, etc.).

```json
{
  "event": "action_done",
  "action": "power_on" | "power_off" | "brightness" | "orientation" | "test_pattern" | "reconnect"
}
```

---

## 3. Gestion côté frontend (`src/main.js`)

Le frontend écoute deux canaux d’événements Tauri :
- `panel-log` : alimente la zone de journal système (`#log`).
- `panel-event` : met à jour la pastille de statut BLE, les cartes de statistiques (Discord / TikTok) et synchronise le canvas de simulation sans aucune dépendance textuelle aux messages de log.
