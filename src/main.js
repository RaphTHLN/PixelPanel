import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import sceneSchema from "../schema/scene.schema.json";
import "./styles.css";

const $ = (selector) => document.querySelector(selector);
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

const displayNames = {
  all: "Tout",
  clock: "Horloge",
  members: "Discord",
  tiktok: "TikTok",
  both: "Horloge et Discord",
  scene: "Scène personnalisée",
};

const animationStyleNames = {
  pulse_scan: "Pulsation + balayage",
  pulse: "Pulsation",
  scan: "Balayage",
  static: "Statique",
};

const layerNames = {
  text: "Texte libre",
  clock: "Horloge",
  discord_members: "Membres Discord",
  discord_online: "Présents Discord",
  tiktok_followers: "Abonnés TikTok",
  btc_logo: "Logo BTC",
};

const defaultScene = {
  name: "Scène BreakTheCode",
  layers: [
    { type: "btc_logo", x: 1, y: 1 },
    { type: "discord_members", x: 25, y: 4, font_size: 12, color: "#00ff40" },
  ],
};

let scene = structuredClone(defaultScene);
let selectedLayer = 0;
let drag = null;
let processState = { running: false, kind: null };
let lastCounts = { members: "----", online: "----", tiktok: "----" };
let reconnectConfig = null;
let activeAnimationTimer = null;
let renderDebounceTimer = null;

function log(message, kind = "normal") {
  const entry = document.createElement("p");
  entry.className = `log-entry ${kind}`;
  entry.textContent = `${new Date().toLocaleTimeString("fr-FR")}  ${message}`;
  $("#log").querySelector(".log-empty")?.remove();
  $("#log").append(entry);
  $("#log").scrollTop = $("#log").scrollHeight;
}

function enhanceDropdowns() {
  const dropdowns = [];
  for (const select of document.querySelectorAll("select")) {
    const wrapper = document.createElement("div");
    wrapper.className = "custom-select";
    select.before(wrapper);
    wrapper.append(select);
    select.hidden = true;

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "select-trigger";
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    const label = select.labels?.[0]?.textContent?.trim() || select.getAttribute("aria-label");
    if (label) trigger.setAttribute("aria-label", label);
    const menu = document.createElement("div");
    menu.className = "select-menu";
    menu.id = `${select.id}-options`;
    menu.setAttribute("role", "listbox");
    trigger.setAttribute("aria-controls", menu.id);
    wrapper.append(trigger, menu);

    const options = [...select.options].map((option) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "select-option";
      item.setAttribute("role", "option");
      item.dataset.value = option.value;
      item.textContent = option.textContent;
      item.addEventListener("click", () => selectValue(option.value));
      menu.append(item);
      return item;
    });

    function selectValue(value, restoreFocus = true) {
      select.value = value;
      trigger.textContent = select.selectedOptions[0]?.textContent ?? "";
      for (const option of options) {
        const selected = option.dataset.value === value;
        option.setAttribute("aria-selected", String(selected));
        option.classList.toggle("selected", selected);
      }
      trigger.setAttribute("aria-expanded", "false");
      menu.hidden = true;
      select.dispatchEvent(new Event("change", { bubbles: true }));
      if (restoreFocus) trigger.focus();
    }

    function close() {
      trigger.setAttribute("aria-expanded", "false");
      menu.hidden = true;
    }

    function open() {
      for (const dropdown of dropdowns) dropdown.close();
      menu.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      options.find((option) => option.dataset.value === select.value)?.focus();
    }

    trigger.addEventListener("click", () => {
      if (menu.hidden) open();
      else close();
    });
    trigger.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        open();
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        menu.hidden ? open() : close();
      }
    });
    menu.addEventListener("keydown", (event) => {
      const currentIndex = options.indexOf(document.activeElement);
      if (event.key === "Escape") {
        close();
        trigger.focus();
      } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const direction = event.key === "ArrowDown" ? 1 : -1;
        options[(currentIndex + direction + options.length) % options.length]?.focus();
      } else if (event.key === "Home" || event.key === "End") {
        event.preventDefault();
        options[event.key === "Home" ? 0 : options.length - 1]?.focus();
      } else if (event.key === "Tab") {
        close();
      }
    });
    selectValue(select.value, false);
    dropdowns.push({ close });
  }

  document.addEventListener("pointerdown", (event) => {
    if (!event.target.closest(".custom-select")) {
      for (const dropdown of dropdowns) dropdown.close();
    }
  });
}

function setStatus(label, tone = "offline") {
  $("#status-label").textContent = label;
  $("#status-dot").className = `status-dot ${tone}`;
}

function updateProcessState(state) {
  processState = state;
  $("#start-button").disabled = state.running;
  $("#stop-button").disabled = !state.running;
  $("#reconnect-button").disabled = state.running && state.kind !== "display";
  for (const button of document.querySelectorAll("[data-action], #orientation-button")) {
    button.disabled = state.running;
  }
  if (state.running) {
    setStatus(state.kind === "action" ? "Commande en cours" : "Démarrage…", "connecting");
  } else {
    setStatus("Hors ligne", "offline");
  }
}

function drawDotMatrix(ctx, rContext, width, height) {
  const { data } = rContext.getImageData(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
  const pitchX = width / MATRIX_WIDTH;
  const pitchY = height / MATRIX_HEIGHT;
  const radius = Math.min(pitchX, pitchY) * 0.34;
  ctx.fillStyle = "#050a07";
  ctx.fillRect(0, 0, width, height);
  for (let y = 0; y < MATRIX_HEIGHT; y += 1) {
    for (let x = 0; x < MATRIX_WIDTH; x += 1) {
      const offset = (y * MATRIX_WIDTH + x) * 4;
      const red = data[offset];
      const green = data[offset + 1];
      const blue = data[offset + 2];
      const isLit = red + green + blue > 45;
      ctx.beginPath();
      ctx.arc((x + 0.5) * pitchX, (y + 0.5) * pitchY, radius, 0, Math.PI * 2);
      ctx.fillStyle = isLit ? `rgb(${red} ${green} ${blue})` : "#132019";
      ctx.fill();
      ctx.strokeStyle = isLit ? "#356b43" : "#1d3023";
      ctx.lineWidth = Math.max(0.65, radius * 0.15);
      ctx.stroke();
    }
  }
}

function renderDashboardPreview() {
  context.clearRect(0, 0, canvas.width, canvas.height);
  if ($("#preview-style").value === "dots") {
    drawDotMatrix(context, rasterContext, canvas.width, canvas.height);
  } else {
    context.imageSmoothingEnabled = false;
    context.drawImage(rasterCanvas, 0, 0, canvas.width, canvas.height);
  }
}

function renderEditorPreview() {
  sceneContext.clearRect(0, 0, sceneCanvas.width, sceneCanvas.height);
  drawDotMatrix(sceneContext, editorRasterContext, sceneCanvas.width, sceneCanvas.height);

  if (scene.layers[selectedLayer]) {
    const layer = scene.layers[selectedLayer];
    const pitchX = sceneCanvas.width / MATRIX_WIDTH;
    const pitchY = sceneCanvas.height / MATRIX_HEIGHT;
    sceneContext.strokeStyle = "#ffffff";
    sceneContext.lineWidth = 1.5;
    sceneContext.strokeRect(Number(layer.x) * pitchX, Number(layer.y) * pitchY, 8 * pitchX, 7 * pitchY);
  }
}

function setDashboardFrame(base64Png) {
  const img = new Image();
  img.onload = () => {
    rasterContext.clearRect(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
    rasterContext.drawImage(img, 0, 0);
    renderDashboardPreview();
  };
  img.src = `data:image/png;base64,${base64Png}`;
}

function handleFrameEvent(payload) {
  if (activeAnimationTimer) {
    clearInterval(activeAnimationTimer);
    activeAnimationTimer = null;
  }
  if (payload.frames && payload.frames.length > 1) {
    const frames = payload.frames;
    let frameIndex = 0;
    setDashboardFrame(frames[0]);
    activeAnimationTimer = setInterval(() => {
      frameIndex = (frameIndex + 1) % frames.length;
      setDashboardFrame(frames[frameIndex]);
    }, payload.duration_ms || 120);
  } else if (payload.image) {
    setDashboardFrame(payload.image);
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
      lastCounts.members = payload.members;
      $("#members-stat").textContent = payload.members;
    }
    if (payload.online !== undefined) {
      lastCounts.online = payload.online;
      $("#online-stat").textContent = payload.online;
    }
    if (payload.tiktok !== undefined) {
      lastCounts.tiktok = payload.tiktok;
      const statElem = $("#tiktok-stat");
      if (statElem) {
        statElem.textContent = payload.tiktok;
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
      lastCounts.tiktok = "N/A";
      const statElem = $("#tiktok-stat");
      if (statElem) {
        statElem.textContent = "N/A";
        statElem.classList.add("stale");
        statElem.title = payload.error ? `Source TikTok indisponible : ${payload.error}` : "Source TikTok indisponible";
      }
      log(`Données TikTok indisponibles (${payload.error || "erreur inconnue"}), affichage forcé à N/A.`, "warning");
    }
  } else if (event === "frame") {
    handleFrameEvent(payload);
  } else if (event === "action_done") {
    if (payload.action === "power_off") {
      rasterContext.clearRect(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
      renderDashboardPreview();
    }
  }
}

function refreshLayerList() {
  const list = $("#layer-list");
  list.replaceChildren();
  scene.layers.forEach((layer, index) => {
    const item = document.createElement("button");
    item.className = `layer-item${index === selectedLayer ? " selected" : ""}`;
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
  $("#layer-count").textContent = String(scene.layers.length).padStart(2, "0");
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
    display: $("#display-mode").value,
    brightness: Number($("#brightness").value),
    animationStyle: $("#animation").value,
    animationSpeedMs: Number($("#speed").value),
    scene: $("#display-mode").value === "scene" ? scene : null,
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
    document.querySelectorAll(".tab, .page").forEach((element) => element.classList.remove("active"));
    tab.classList.add("active");
    $(`#${tab.dataset.tab}`).classList.add("active");
  }));
  $("#start-button").addEventListener("click", () => startPanel());
  $("#stop-button").addEventListener("click", () => invoke("stop_panel").catch((error) => log(String(error), "error")));
  $("#brightness").addEventListener("input", (event) => {
    $("#brightness-value").textContent = `${event.target.value} %`;
  });
  $("#speed").addEventListener("input", (event) => {
    $("#speed-value").textContent = `${event.target.value} ms`;
  });
  $("#display-mode").addEventListener("change", (event) => {
    const mode = event.target.value;
    $("#preview-mode").textContent = `Mode ${displayNames[mode] ?? mode} · 64×16`;
  });
  $("#preview-style").addEventListener("change", () => renderDashboardPreview());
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
  $("#orientation-button").addEventListener("click", () => runAction("orientation", Number($("#orientation").value)));
  $("#clear-log").addEventListener("click", () => $("#log").replaceChildren());
  $("#save-scene").addEventListener("click", () => saveScene());
  $("#add-layer").addEventListener("click", () => {
    const type = $("#layer-type").value;
    const layer = {
      type,
      x: type === "btc_logo" || type === "text" || type === "clock" ? 1 : 25,
      y: type === "btc_logo" ? 1 : 4,
      font_size: type === "clock" || type.startsWith("discord_") || type === "tiktok_followers" ? 12 : 8,
      color: "#00ff40",
    };
    if (type === "text") layer.text = "BTC";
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
  const layerSelect = $("#layer-type");
  if (layerSelect && schemaLayerTypes.length > 0) {
    layerSelect.replaceChildren();
    for (const type of schemaLayerTypes) {
      const option = document.createElement("option");
      option.value = type;
      option.textContent = layerNames[type] || type;
      layerSelect.append(option);
    }
  }

  const animSelect = $("#animation");
  if (animSelect && schemaAnimationStyles.length > 0) {
    animSelect.replaceChildren();
    for (const style of schemaAnimationStyles) {
      const option = document.createElement("option");
      option.value = style;
      option.textContent = animationStyleNames[style] || style;
      animSelect.append(option);
    }
  }
}

async function init() {
  populateSchemaOptions();
  enhanceDropdowns();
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
    if (state.running) setStatus("En cours", "online");
    updateProcessState(state);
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
