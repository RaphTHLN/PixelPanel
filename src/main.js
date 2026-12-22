import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import sceneSchema from "../schema/scene.schema.json";
import "./styles.css";

const $ = (selector) => document.querySelector(selector);
const choice = (name) => $(`input[name="${name}"]:checked`).value;
const canvas = $("#preview");
const context = canvas.getContext("2d");
context.imageSmoothingEnabled = false;

const sceneCanvas = $("#scene-canvas");
const sceneContext = sceneCanvas.getContext("2d");
sceneContext.imageSmoothingEnabled = false;

const MATRIX_WIDTH = 64;
const MATRIX_HEIGHT = 16;

const rasterCanvas = document.createElement("canvas");
rasterCanvas.width = MATRIX_WIDTH;
rasterCanvas.height = MATRIX_HEIGHT;
const rasterContext = rasterCanvas.getContext("2d", { willReadFrequently: true });

const editorRasterCanvas = document.createElement("canvas");
editorRasterCanvas.width = MATRIX_WIDTH;
editorRasterCanvas.height = MATRIX_HEIGHT;
const editorRasterContext = editorRasterCanvas.getContext("2d", { willReadFrequently: true });

const schemaLayerTypes = sceneSchema.definitions?.layerTypes?.enum ?? [];
const schemaAnimationStyles = sceneSchema.definitions?.animationStyles?.enum ?? [];

const animationStyleNames = {
  pulse_scan: "Pulsation + balayage",
  pulse: "Pulsation",
  scan: "Balayage",
  static: "Statique",
};

const layerNames = {
  text: "Texte",
  clock: "Horloge",
  discord_members: "Membres Discord",
  discord_online: "Présents Discord",
  tiktok_followers: "Abonnés TikTok",
  btc_logo: "Logo",
};

const defaultScene = {
  name: "Scène PixelPanel",
  layers: [
    { type: "btc_logo", x: 1, y: 1 },
    { type: "discord_members", x: 25, y: 4, font_size: 12, color: "#00ff40" },
  ],
};

let scene = structuredClone(defaultScene);
let selectedLayer = 0;
let drag = null;
let processState = { running: false, kind: null };
let reconnectConfig = null;
let renderDebounceTimer = null;

function log(message, kind = "normal") {
  const entry = document.createElement("p");
  entry.className = `log-entry ${kind}`;
  entry.textContent = `${new Date().toLocaleTimeString("fr-FR")}  ${message}`;
  $("#log").querySelector(".log-empty")?.remove();
  $("#log").append(entry);
  $("#log").scrollTop = $("#log").scrollHeight;
}

function setStatus(label, tone = "offline") {
  $("#status-label").textContent = label;
  $("#status-dot").className = `status-dot ${tone}`;
}

function updateProcessState(state) {
  processState = state;
  $("#start-button").disabled = state.running;
  $("#stop-button").disabled = !state.running;
  const live = state.running && state.kind === "display";
  $("#reconnect-button").disabled = state.running && !live;
  $("#reconnect-button").textContent = live ? "Relancer avec ces réglages" : "Reconnecter le panneau";
  $("#preview-caption").textContent = `${live ? "En direct" : "À l’arrêt"} · 64 × 16`;
  for (const button of document.querySelectorAll("[data-action], #orientation-button")) {
    button.disabled = state.running;
  }
  if (state.running) {
    setStatus(state.kind === "action" ? "Commande en cours" : "Démarrage…", "connecting");
  } else {
    setStatus("Hors ligne", "offline");
  }
}

function drawDotMatrix(ctx, data, stride, width, height, gain = 1) {
  const pitchX = width / MATRIX_WIDTH;
  const pitchY = height / MATRIX_HEIGHT;
  const radius = Math.min(pitchX, pitchY) * 0.4;
  ctx.fillStyle = "#0b0b0c";
  ctx.fillRect(0, 0, width, height);
  for (let y = 0; y < MATRIX_HEIGHT; y += 1) {
    for (let x = 0; x < MATRIX_WIDTH; x += 1) {
      const offset = (y * MATRIX_WIDTH + x) * stride;
      const red = data[offset] * gain;
      const green = data[offset + 1] * gain;
      const blue = data[offset + 2] * gain;
      ctx.beginPath();
      ctx.arc((x + 0.5) * pitchX, (y + 0.5) * pitchY, radius, 0, Math.PI * 2);
      ctx.fillStyle = `rgb(${Math.max(red, 27)} ${Math.max(green, 27)} ${Math.max(blue, 30)})`;
      ctx.fill();
    }
  }
}

// --- Aperçu animé du tableau de bord -------------------------------------
// Chaque LED tend vers sa couleur cible : montée quasi instantanée, extinction
// en fondu (rémanence), comme une vraie matrice. Un nouveau contenu entre par
// un balayage colonne par colonne avec une tête d'écriture légèrement plus vive.
const LED_COUNT = MATRIX_WIDTH * MATRIX_HEIGHT;
const MOTION = {
  riseMs: 16,
  fallMs: 90,
  powerOffFallMs: 420,
  revealMs: 460,
  headColumns: 3,
  headBoost: 0.45,
  counterMs: 700,
};
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const ledCurrent = new Float32Array(LED_COUNT * 3);
const ledTarget = new Float32Array(LED_COUNT * 3);
const smoothCanvas = document.createElement("canvas");
smoothCanvas.width = MATRIX_WIDTH;
smoothCanvas.height = MATRIX_HEIGHT;
const smoothContext = smoothCanvas.getContext("2d");
const smoothImage = smoothContext.createImageData(MATRIX_WIDTH, MATRIX_HEIGHT);

let playback = null;
let reveal = null;
let poweredOff = false;
let loopHandle = null;
let lastTick = 0;
let frameToken = 0;

function brightnessGain() {
  return 0.35 + 0.65 * (Number($("#brightness").value) / 100);
}

function easeOutQuart(t) {
  return 1 - (1 - t) ** 4;
}

function renderDashboardPreview() {
  const gain = brightnessGain();
  if (choice("preview-style") === "dots") {
    drawDotMatrix(context, ledCurrent, 3, canvas.width, canvas.height, gain);
    return;
  }
  const pixels = smoothImage.data;
  for (let i = 0, j = 0; i < ledCurrent.length; i += 3, j += 4) {
    pixels[j] = ledCurrent[i] * gain;
    pixels[j + 1] = ledCurrent[i + 1] * gain;
    pixels[j + 2] = ledCurrent[i + 2] * gain;
    pixels[j + 3] = 255;
  }
  smoothContext.putImageData(smoothImage, 0, 0);
  context.imageSmoothingEnabled = false;
  context.drawImage(smoothCanvas, 0, 0, canvas.width, canvas.height);
}

function computeTarget(now) {
  if (poweredOff || !playback) {
    ledTarget.fill(0);
    return;
  }
  const { frames, durationMs, startedAt } = playback;
  const index = frames.length > 1 ? Math.floor((now - startedAt) / durationMs) % frames.length : 0;
  const frame = frames[index];
  if (!reveal) {
    ledTarget.set(frame);
    return;
  }
  const progress = Math.min(1, (now - reveal.startedAt) / MOTION.revealMs);
  if (progress >= 1) {
    reveal = null;
    ledTarget.set(frame);
    return;
  }
  const edge = easeOutQuart(progress) * (MATRIX_WIDTH + MOTION.headColumns);
  for (let y = 0; y < MATRIX_HEIGHT; y += 1) {
    for (let x = 0; x < MATRIX_WIDTH; x += 1) {
      const i = (y * MATRIX_WIDTH + x) * 3;
      if (x < edge) {
        const behind = edge - x;
        const boost = behind < MOTION.headColumns ? 1 + MOTION.headBoost * (1 - behind / MOTION.headColumns) : 1;
        ledTarget[i] = Math.min(255, frame[i] * boost);
        ledTarget[i + 1] = Math.min(255, frame[i + 1] * boost);
        ledTarget[i + 2] = Math.min(255, frame[i + 2] * boost);
      } else {
        ledTarget[i] = reveal.from[i];
        ledTarget[i + 1] = reveal.from[i + 1];
        ledTarget[i + 2] = reveal.from[i + 2];
      }
    }
  }
}

function tick(now) {
  const dt = lastTick ? Math.min(64, now - lastTick) : 16;
  lastTick = now;
  computeTarget(now);
  const fallMs = reducedMotion.matches ? 1 : poweredOff ? MOTION.powerOffFallMs : MOTION.fallMs;
  const rise = 1 - Math.exp(-dt / MOTION.riseMs);
  const fall = 1 - Math.exp(-dt / fallMs);
  let settled = true;
  for (let i = 0; i < ledCurrent.length; i += 1) {
    const diff = ledTarget[i] - ledCurrent[i];
    if (Math.abs(diff) < 0.5) {
      ledCurrent[i] = ledTarget[i];
    } else {
      ledCurrent[i] += diff * (diff > 0 ? rise : fall);
      settled = false;
    }
  }
  renderDashboardPreview();
  const animating = reveal || (!poweredOff && playback?.frames.length > 1);
  if (animating || !settled) {
    loopHandle = requestAnimationFrame(tick);
  } else {
    loopHandle = null;
    lastTick = 0;
  }
}

function ensurePreviewLoop() {
  if (!loopHandle) loopHandle = requestAnimationFrame(tick);
}

function decodeFrame(base64Png) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      rasterContext.clearRect(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
      rasterContext.drawImage(img, 0, 0);
      const { data } = rasterContext.getImageData(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
      const frame = new Float32Array(LED_COUNT * 3);
      for (let i = 0, j = 0; i < frame.length; i += 3, j += 4) {
        frame[i] = data[j];
        frame[i + 1] = data[j + 1];
        frame[i + 2] = data[j + 2];
      }
      resolve(frame);
    };
    img.onerror = () => reject(new Error("image d’aperçu illisible"));
    img.src = `data:image/png;base64,${base64Png}`;
  });
}

async function handleFrameEvent(payload) {
  const sources = payload.frames?.length > 1 ? payload.frames : payload.image ? [payload.image] : [];
  if (!sources.length) return;
  const token = ++frameToken;
  let frames;
  try {
    frames = await Promise.all(sources.map(decodeFrame));
  } catch (error) {
    log(`Aperçu : ${error.message}`, "warning");
    return;
  }
  if (token !== frameToken) return;
  const now = performance.now();
  reveal = reducedMotion.matches ? null : { from: ledTarget.slice(), startedAt: now };
  playback = { frames, durationMs: Math.max(40, payload.duration_ms || 120), startedAt: now };
  poweredOff = false;
  ensurePreviewLoop();
}

function powerOffPreview() {
  frameToken += 1;
  poweredOff = true;
  reveal = null;
  playback = null;
  ensurePreviewLoop();
}

// Les compteurs défilent jusqu’à leur nouvelle valeur au lieu de sauter.
const counterTweens = new WeakMap();

function setCounter(element, value) {
  if (!element) return;
  cancelAnimationFrame(counterTweens.get(element) ?? 0);
  const next = String(value).trim() === "" ? NaN : Number(String(value).replace(/\s/g, ""));
  const text = Number.isFinite(next) ? next.toLocaleString("fr-FR") : String(value);
  const previous = Number(element.textContent.replace(/\s/g, ""));
  if (reducedMotion.matches || !Number.isFinite(next) || !Number.isFinite(previous) || element.textContent.trim() === "" || previous === next) {
    element.textContent = text;
    return;
  }
  const startedAt = performance.now();
  const step = (now) => {
    const progress = Math.min(1, (now - startedAt) / MOTION.counterMs);
    if (progress >= 1) {
      element.textContent = text;
      counterTweens.delete(element);
      return;
    }
    element.textContent = Math.round(previous + (next - previous) * easeOutQuart(progress)).toLocaleString("fr-FR");
    counterTweens.set(element, requestAnimationFrame(step));
  };
  counterTweens.set(element, requestAnimationFrame(step));
}

function renderEditorPreview() {
  sceneContext.clearRect(0, 0, sceneCanvas.width, sceneCanvas.height);
  const { data } = editorRasterContext.getImageData(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
  drawDotMatrix(sceneContext, data, 4, sceneCanvas.width, sceneCanvas.height);

  if (scene.layers[selectedLayer]) {
    const layer = scene.layers[selectedLayer];
    const pitchX = sceneCanvas.width / MATRIX_WIDTH;
    const pitchY = sceneCanvas.height / MATRIX_HEIGHT;
    sceneContext.strokeStyle = "#ffb224";
    sceneContext.lineWidth = 2;
    sceneContext.strokeRect(Number(layer.x) * pitchX, Number(layer.y) * pitchY, 8 * pitchX, 7 * pitchY);
  }
}

function scheduleSceneRender() {
  if (renderDebounceTimer) clearTimeout(renderDebounceTimer);
  renderDebounceTimer = setTimeout(async () => {
    if (!window.__TAURI_INTERNALS__) return;
    try {
      const b64 = await invoke("render_scene_preview", { scene });
      const img = new Image();
      img.onload = () => {
        editorRasterContext.clearRect(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
        editorRasterContext.drawImage(img, 0, 0);
        renderEditorPreview();
      };
      img.src = `data:image/png;base64,${b64}`;
    } catch (error) {
      log(`Rendu de la scène : ${error}`, "error");
    }
  }, 150);
}

function handlePanelEvent(payload) {
  if (!payload || typeof payload !== "object") return;
  const { event } = payload;
  if (event === "status") {
    const statusMap = {
      connecting: ["Connexion…", "connecting"],
      connected: ["Connecté", "online"],
      reconnecting: ["Reconnexion…", "connecting"],
      offline: ["Déconnecté", "offline"],
    };
    const [label, tone] = statusMap[payload.state] || ["Hors ligne", "offline"];
    setStatus(label, tone);
  } else if (event === "counts") {
    if (payload.members !== undefined) {
      setCounter($("#members-stat"), payload.members);
    }
    if (payload.online !== undefined) {
      setCounter($("#online-stat"), payload.online);
    }
    if (payload.tiktok !== undefined) {
      const statElem = $("#tiktok-stat");
      if (statElem) {
        setCounter(statElem, payload.tiktok);
        if (payload.tiktok === "N/A") {
          statElem.classList.add("stale");
        } else {
          statElem.classList.remove("stale");
          statElem.removeAttribute("title");
        }
      }
    }
  } else if (event === "source_stale") {
    if (payload.source === "tiktok") {
      const statElem = $("#tiktok-stat");
      if (statElem) {
        setCounter(statElem, "N/A");
        statElem.classList.add("stale");
        statElem.title = payload.error ? `Source TikTok indisponible : ${payload.error}` : "Source TikTok indisponible";
      }
      log(`Données TikTok indisponibles (${payload.error || "erreur inconnue"}), affichage forcé à N/A.`, "warning");
    }
  } else if (event === "frame") {
    handleFrameEvent(payload);
  } else if (event === "action_done") {
    if (payload.action === "power_off") {
      powerOffPreview();
    }
  }
}

function refreshLayerList() {
  const list = $("#layer-list");
  list.replaceChildren();
  scene.layers.forEach((layer, index) => {
    const item = document.createElement("button");
    item.className = `layer-item${index === selectedLayer ? " selected" : ""}`;
    item.setAttribute("aria-pressed", String(index === selectedLayer));
    item.style.setProperty("--swatch", layer.type === "btc_logo" ? "#ffb000" : layer.color ?? "#00ff40");
    const name = document.createElement("span");
    name.className = "layer-type";
    name.textContent = layerNames[layer.type] ?? layer.type;
    const position = document.createElement("span");
    position.className = "layer-position";
    position.textContent = `${layer.x}, ${layer.y}`;
    item.append(name, position);
    item.addEventListener("click", () => selectLayer(index));
    list.append(item);
  });
  if (!scene.layers.length) {
    const empty = document.createElement("p");
    empty.className = "layer-empty";
    empty.textContent = "La scène est vide";
    list.append(empty);
  }
  $("#layer-count").textContent = String(scene.layers.length);
  $("#remove-layer").disabled = !scene.layers.length;
  syncLayerProperties();
}

function selectLayer(index) {
  selectedLayer = index;
  refreshLayerList();
  renderEditorPreview();
}

function syncLayerProperties() {
  const layer = scene.layers[selectedLayer];
  const isText = layer?.type === "text";
  $("#layer-text").disabled = !isText;
  $("#layer-text").value = isText ? layer.text ?? "" : "";
  $("#layer-color").value = layer?.color ?? "#00ff40";
  $("#layer-color").disabled = !layer || layer.type === "btc_logo";
  $("#font-size").value = layer?.font_size ?? 8;
  $("#font-size").disabled = !layer || layer.type === "btc_logo";
  $("#font-size-value").textContent = `${$("#font-size").value} px`;
}

function sceneCoordinates(event) {
  const rect = sceneCanvas.getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(63, Math.floor(((event.clientX - rect.left) / rect.width) * 64))),
    y: Math.max(0, Math.min(15, Math.floor(((event.clientY - rect.top) / rect.height) * 16))),
  };
}

function closestLayer(point) {
  if (!scene.layers.length) return -1;
  return scene.layers.reduce((best, layer, index) => {
    const distance = (Number(layer.x) - point.x) ** 2 + (Number(layer.y) - point.y) ** 2;
    return distance < best.distance ? { index, distance } : best;
  }, { index: 0, distance: Infinity }).index;
}

async function saveScene(showMessage = true) {
  try {
    await invoke("save_scene", { scene });
    if (showMessage) log("Scène enregistrée dans scene.json.", "success");
  } catch (error) {
    log(`Enregistrement de la scène impossible : ${error}`, "error");
  }
}

function panelOptions() {
  return {
    display: choice("display-mode"),
    brightness: Number($("#brightness").value),
    animationStyle: choice("animation"),
    animationSpeedMs: Number($("#speed").value),
    scene: choice("display-mode") === "scene" ? scene : null,
  };
}

async function startPanel(options = panelOptions()) {
  try {
    await invoke("start_panel", options);
    setStatus("Démarrage…", "connecting");
  } catch (error) {
    log(`Démarrage impossible : ${error}`, "error");
    setStatus("Erreur", "offline");
  }
}

async function runAction(action, orientation = 0) {
  try {
    await invoke("run_panel_action", {
      action,
      brightness: Number($("#brightness").value),
      orientation,
    });
  } catch (error) {
    log(`Action ${action} impossible : ${error}`, "error");
  }
}

function bindEvents() {
  document.querySelectorAll(".tab").forEach((tab) => tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((element) => element.removeAttribute("aria-current"));
    document.querySelectorAll(".page").forEach((element) => element.classList.remove("active"));
    tab.setAttribute("aria-current", "page");
    $(`#${tab.dataset.tab}`).classList.add("active");
  }));
  $("#start-button").addEventListener("click", () => startPanel());
  $("#stop-button").addEventListener("click", () => invoke("stop_panel").catch((error) => log(String(error), "error")));
  $("#brightness").addEventListener("input", (event) => {
    $("#brightness-value").textContent = `${event.target.value} %`;
    if (!loopHandle) renderDashboardPreview();
  });
  $("#speed").addEventListener("input", (event) => {
    $("#speed-value").textContent = `${event.target.value} ms`;
  });
  document.querySelectorAll('input[name="preview-style"]').forEach((input) => {
    input.addEventListener("change", () => renderDashboardPreview());
  });
  $("#reconnect-button").addEventListener("click", async () => {
    if (processState.running && processState.kind === "display") {
      reconnectConfig = panelOptions();
      await invoke("stop_panel").catch((error) => log(String(error), "error"));
    } else {
      await runAction("reconnect");
    }
  });
  document.querySelectorAll("[data-action]").forEach((button) => button.addEventListener("click", async () => {
    if (button.dataset.action === "power_off" && !window.confirm("Confirmer l’extinction du panneau LED ?")) return;
    await runAction(button.dataset.action);
  }));
  $("#orientation-button").addEventListener("click", () => runAction("orientation", Number(choice("orientation"))));
  $("#clear-log").addEventListener("click", () => $("#log").replaceChildren());
  $("#save-scene").addEventListener("click", () => saveScene());
  $("#add-layer").addEventListener("click", (event) => {
    const { type } = event.target.dataset;
    if (!type) return;
    const layer = {
      type,
      x: type === "btc_logo" || type === "text" || type === "clock" ? 1 : 25,
      y: type === "btc_logo" ? 1 : 4,
      font_size: type === "clock" || type.startsWith("discord_") || type === "tiktok_followers" ? 12 : 8,
      color: "#00ff40",
    };
    if (type === "text") layer.text = "Texte";
    scene.layers.push(layer);
    selectLayer(scene.layers.length - 1);
    scheduleSceneRender();
  });
  $("#remove-layer").addEventListener("click", () => {
    if (selectedLayer < 0 || !scene.layers.length) return;
    scene.layers.splice(selectedLayer, 1);
    selectedLayer = scene.layers.length ? Math.min(selectedLayer, scene.layers.length - 1) : -1;
    refreshLayerList();
    scheduleSceneRender();
  });
  $("#layer-text").addEventListener("input", (event) => {
    const layer = scene.layers[selectedLayer];
    if (layer?.type === "text") {
      layer.text = event.target.value.slice(0, 40);
      scheduleSceneRender();
    }
  });
  $("#layer-color").addEventListener("input", (event) => {
    const layer = scene.layers[selectedLayer];
    if (layer && layer.type !== "btc_logo") {
      layer.color = event.target.value;
      scheduleSceneRender();
    }
  });
  $("#font-size").addEventListener("input", (event) => {
    $("#font-size-value").textContent = `${event.target.value} px`;
    if (scene.layers[selectedLayer]) {
      scene.layers[selectedLayer].font_size = Number(event.target.value);
      scheduleSceneRender();
    }
  });
  sceneCanvas.addEventListener("pointerdown", (event) => {
    if (!scene.layers.length) return;
    const point = sceneCoordinates(event);
    selectedLayer = closestLayer(point);
    const layer = scene.layers[selectedLayer];
    drag = { point, x: Number(layer.x), y: Number(layer.y) };
    sceneCanvas.setPointerCapture(event.pointerId);
    refreshLayerList();
    renderEditorPreview();
  });
  sceneCanvas.addEventListener("pointermove", (event) => {
    if (!drag) return;
    const point = sceneCoordinates(event);
    const layer = scene.layers[selectedLayer];
    layer.x = Math.max(0, Math.min(63, drag.x + point.x - drag.point.x));
    layer.y = Math.max(0, Math.min(15, drag.y + point.y - drag.point.y));
    refreshLayerList();
    scheduleSceneRender();
  });
  sceneCanvas.addEventListener("pointerup", () => { drag = null; });
  sceneCanvas.addEventListener("pointercancel", () => { drag = null; });
}

function populateSchemaOptions() {
  for (const type of schemaLayerTypes) {
    const button = document.createElement("button");
    button.className = "button";
    button.dataset.type = type;
    button.textContent = layerNames[type] ?? type;
    $("#add-layer").append(button);
  }
  schemaAnimationStyles.forEach((style, index) => {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "radio";
    input.name = "animation";
    input.value = style;
    input.checked = index === 0;
    const text = document.createElement("span");
    text.textContent = animationStyleNames[style] ?? style;
    label.append(input, text);
    $("#animation").append(label);
  });
}

async function init() {
  populateSchemaOptions();
  bindEvents();
  refreshLayerList();
  renderDashboardPreview();
  renderEditorPreview();

  if (!window.__TAURI_INTERNALS__) {
    for (const button of document.querySelectorAll(
      "#start-button, #stop-button, #reconnect-button, [data-action], #orientation-button, #save-scene",
    )) {
      button.disabled = true;
    }
    log("Aperçu navigateur uniquement — les commandes du panneau sont désactivées.");
    return;
  }
  try {
    scene = await invoke("get_scene");
    if (!scene.layers.length) selectedLayer = -1;
    else selectedLayer = Math.min(selectedLayer, scene.layers.length - 1);
    refreshLayerList();
    scheduleSceneRender();

    const state = await invoke("get_process_state");
    updateProcessState(state);
    if (state.running) setStatus("En cours", "online");
  } catch (error) {
    log(`Initialisation : ${error}`, "error");
  }
  await listen("panel-log", (event) => {
    log(event.payload);
  });
  await listen("panel-event", (event) => {
    handlePanelEvent(event.payload);
  });
  await listen("panel-process", async (event) => {
    updateProcessState(event.payload);
    if (!event.payload.running && reconnectConfig) {
      const config = reconnectConfig;
      reconnectConfig = null;
      await startPanel(config);
    }
    if (!event.payload.running && event.payload.exitCode !== 0 && event.payload.exitCode !== null) {
      log(`Le processus panneau s’est arrêté (code ${event.payload.exitCode}).`, "error");
    }
  });
}

init();
