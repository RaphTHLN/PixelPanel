import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import btcLogoUrl from "../BTC.png";
import "./styles.css";

const $ = (selector) => document.querySelector(selector);
const canvas = $("#preview");
const context = canvas.getContext("2d");
const sceneCanvas = $("#scene-canvas");
const sceneContext = sceneCanvas.getContext("2d");
const rasterCanvas = document.createElement("canvas");
rasterCanvas.width = 64;
rasterCanvas.height = 16;
const rasterContext = rasterCanvas.getContext("2d", { willReadFrequently: true });
const smoothCanvas = document.createElement("canvas");
smoothCanvas.width = 960;
smoothCanvas.height = 240;
const smoothContext = smoothCanvas.getContext("2d");
const MATRIX_WIDTH = 64;
const MATRIX_HEIGHT = 16;
const PIXEL_SCALE = 15;
const NUMBER_AREA = { left: 24, right: 63, center: 43 };
const displayNames = {
  all: "Tout",
  clock: "Horloge",
  members: "Discord",
  tiktok: "TikTok",
  both: "Horloge et Discord",
  scene: "Scène personnalisée",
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
const logo = new Image();
const tintedLogo = document.createElement("canvas");
tintedLogo.width = 12;
tintedLogo.height = 12;
logo.addEventListener("load", () => {
  const tintContext = tintedLogo.getContext("2d");
  tintContext.drawImage(logo, 0, 0, 12, 12);
  tintContext.globalCompositeOperation = "source-in";
  tintContext.fillStyle = "#00ff40";
  tintContext.fillRect(0, 0, 12, 12);
});
logo.src = btcLogoUrl;

let scene = structuredClone(defaultScene);
let selectedLayer = 0;
let drag = null;
let processState = { running: false, kind: null };
let lastCounts = { members: "----", online: "----", tiktok: "----" };
let previewStarted = performance.now();
let previewSource = null;
let previewCount = "----";
let previewOverride = null;
let reconnectConfig = null;
let animationFrame = 0;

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

function updatePreviewFromLog(line) {
  const lower = line.toLowerCase();
  if (lower.includes("connecting to ") || lower.includes("connexion ble")) {
    setStatus("Connexion…", "connecting");
  } else if (lower.includes("connected to ") || lower.includes("panneau connecté.")) {
    setStatus("Connecté", "online");
  } else if (lower.includes("nouvelle tentative ble")) {
    setStatus("Reconnexion…", "connecting");
  } else if (lower.includes("ble device disconnected")) {
    setStatus("Déconnecté", "offline");
  }

  const discord = line.match(/Discord: ([\d ]+) membres approximatifs, ([\d ]+) présents/);
  if (discord) {
    lastCounts.members = discord[1].trim();
    lastCounts.online = discord[2].trim();
    $("#members-stat").textContent = lastCounts.members;
    $("#online-stat").textContent = lastCounts.online;
  }
  const tiktok = line.match(/TikTok @[^:]+ : ([\d ]+) abonnés/);
  if (tiktok) {
    lastCounts.tiktok = tiktok[1].trim();
    $("#tiktok-stat").textContent = lastCounts.tiktok;
  }
  for (const [platform, label] of [["members", "Discord"], ["tiktok", "TikTok"]]) {
    const marker = `Affichage du compteur ${label}: `;
    if (line.includes(marker)) {
      previewSource = platform;
      previewCount = line.split(marker)[1].trim().replace(/\.$/, "");
    }
  }
  if (line.includes("Affichage de l’horloge.")) previewSource = "clock";
  if (line.includes("Affichage de la scène personnalisée.")) previewSource = "scene";
  if (line.includes("Affichage du motif de test.")) previewSource = "test_pattern";
  if (line.includes("Action « power_off » terminée.")) previewSource = "off";
  if (line.includes("Action « power_on » terminée.")) previewSource = "clock";
  if (previewSource) previewOverride = previewSource;
}

function drawText(ctx, text, x, y, size = 8, color = "#00ff40") {
  ctx.fillStyle = color;
  ctx.font = `${size}px monospace`;
  ctx.textBaseline = "top";
  ctx.fillText(String(text), x, y, 64 - x);
}

function drawLogo(ctx, x, y) {
  if (!logo.complete || !logo.naturalWidth) return;
  ctx.drawImage(tintedLogo, x, y);
}

function drawCounter(ctx, source, count) {
  if (source === "members") {
    drawLogo(ctx, 4, 2);
  } else {
    ctx.fillStyle = "#00ff40";
    ctx.font = "13px monospace";
    ctx.textBaseline = "top";
    ctx.fillText("♪", 5, 1);
  }

  ctx.fillStyle = "#005020";
  ctx.fillRect(21, 2, 1, 11);

  const formattedCount = String(count).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  let fontSize = 16;
  ctx.textBaseline = "alphabetic";
  while (fontSize > 6) {
    ctx.font = `${fontSize}px monospace`;
    if (ctx.measureText(formattedCount).width <= NUMBER_AREA.right - NUMBER_AREA.left) break;
    fontSize -= 1;
  }
  ctx.font = `${fontSize}px monospace`;
  ctx.fillStyle = "#00ff40";
  const metrics = ctx.measureText(formattedCount);
  const textHeight = metrics.actualBoundingBoxAscent + metrics.actualBoundingBoxDescent;
  const baseline = (MATRIX_HEIGHT - textHeight) / 2 + metrics.actualBoundingBoxAscent;
  ctx.textAlign = "center";
  ctx.fillText(formattedCount, NUMBER_AREA.center, baseline, NUMBER_AREA.right - NUMBER_AREA.left);
  ctx.textAlign = "start";
}

function drawTestPattern(ctx) {
  ["#f44", "#f80", "#ff4", "#0f5", "#0dd", "#48f", "#a4f", "#fff"].forEach(
    (color, index) => {
      ctx.fillStyle = color;
      ctx.fillRect(index * 8, 0, 8, 16);
    },
  );
}

function drawScene(ctx, now) {
  for (const layer of scene.layers) {
    const x = Number(layer.x);
    const y = Number(layer.y);
    const value = {
      text: layer.text ?? "",
      clock: new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }),
      discord_members: lastCounts.members,
      discord_online: lastCounts.online,
      tiktok_followers: lastCounts.tiktok,
    }[layer.type];
    if (layer.type === "btc_logo") drawLogo(ctx, x, y);
    else drawText(ctx, value, x, y, Number(layer.font_size ?? 8), layer.color ?? "#00ff40");
  }
}

function drawMatrixPixels(ctx, mode, now, editor = false, scale = 1) {
  ctx.save();
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
  if (mode === "off") {
    ctx.restore();
    return;
  }
  if (mode === "test_pattern") {
    drawTestPattern(ctx);
    ctx.restore();
    return;
  }

  if (editor) {
    drawScene(ctx, now);
    if (scene.layers[selectedLayer]) {
      const layer = scene.layers[selectedLayer];
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 0.3;
      ctx.strokeRect(Number(layer.x), Number(layer.y), 8, 7);
    }
  } else {
    const elapsed = (now - previewStarted) / 1000;
    let active = mode;
    if (!previewOverride) {
      if (mode === "both") active = elapsed % 30 < 20 ? "clock" : "members";
      else if (mode === "all") {
        const phase = elapsed % 40;
        active = phase < 20 ? "clock" : phase < 30 ? "members" : "tiktok";
      }
    } else {
      active = previewOverride;
    }
    if (active === "clock") {
      const time = new Date();
      const text = time.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
      ctx.font = "13px monospace";
      ctx.textBaseline = "alphabetic";
      ctx.textAlign = "center";
      ctx.fillStyle = "#00ff40";
      const clockText = time.getSeconds() % 2 ? text.replace(":", " ") : text;
      const metrics = ctx.measureText(clockText);
      const baseline = (MATRIX_HEIGHT - metrics.actualBoundingBoxAscent - metrics.actualBoundingBoxDescent) / 2 + metrics.actualBoundingBoxAscent;
      ctx.fillText(clockText, MATRIX_WIDTH / 2, baseline);
      ctx.textAlign = "start";
    } else if (active === "members" || active === "tiktok") {
      drawCounter(ctx, active, previewCount === "----" ? lastCounts[active] : previewCount);
    } else if (active === "scene") {
      drawScene(ctx, now);
    }
  }

  const animation = $("#animation").value;
  const speed = Number($("#speed").value);
  if (animation === "pulse" || animation === "pulse_scan") {
    ctx.globalAlpha = 0.08 + 0.06 * (0.5 + 0.5 * Math.sin(now / Math.max(100, speed * 7)));
    ctx.fillStyle = "#00ff40";
    ctx.fillRect(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
    ctx.globalAlpha = 1;
  }
  if (animation === "scan" || animation === "pulse_scan") {
    const scanX = ((now / speed) % 64) | 0;
    ctx.fillStyle = "rgba(140,255,170,.35)";
    ctx.fillRect(scanX, 0, 1, MATRIX_HEIGHT);
  }
  ctx.restore();
}

function drawDotMatrix(ctx, width, height) {
  const { data } = rasterContext.getImageData(0, 0, MATRIX_WIDTH, MATRIX_HEIGHT);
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

function drawMatrix(ctx, mode, now, editor = false) {
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  if ($("#preview-style").value === "dots") {
    drawMatrixPixels(rasterContext, mode, now, editor);
    drawDotMatrix(ctx, ctx.canvas.width, ctx.canvas.height);
  } else {
    drawMatrixPixels(smoothContext, mode, now, editor, PIXEL_SCALE);
    ctx.drawImage(smoothCanvas, 0, 0, ctx.canvas.width, ctx.canvas.height);
  }
  ctx.restore();
}

function animate(now) {
  const mode = $("#display-mode").value;
  $("#preview-mode").textContent = `Mode ${displayNames[mode]} · 64×16`;
  drawMatrix(context, mode, now);
  drawMatrix(sceneContext, "scene", now, true);
  animationFrame = requestAnimationFrame(animate);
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
    previewOverride = null;
    previewSource = null;
    previewStarted = performance.now();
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
  $("#display-mode").addEventListener("change", () => {
    previewOverride = null;
    previewStarted = performance.now();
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
  });
  $("#remove-layer").addEventListener("click", () => {
    if (selectedLayer < 0 || !scene.layers.length) return;
    scene.layers.splice(selectedLayer, 1);
    selectedLayer = scene.layers.length ? Math.min(selectedLayer, scene.layers.length - 1) : -1;
    refreshLayerList();
  });
  $("#layer-text").addEventListener("input", (event) => {
    const layer = scene.layers[selectedLayer];
    if (layer?.type === "text") layer.text = event.target.value.slice(0, 40);
  });
  $("#layer-color").addEventListener("input", (event) => {
    const layer = scene.layers[selectedLayer];
    if (layer && layer.type !== "btc_logo") layer.color = event.target.value;
  });
  $("#font-size").addEventListener("input", (event) => {
    $("#font-size-value").textContent = `${event.target.value} px`;
    if (scene.layers[selectedLayer]) scene.layers[selectedLayer].font_size = Number(event.target.value);
  });
  sceneCanvas.addEventListener("pointerdown", (event) => {
    if (!scene.layers.length) return;
    const point = sceneCoordinates(event);
    selectedLayer = closestLayer(point);
    const layer = scene.layers[selectedLayer];
    drag = { point, x: Number(layer.x), y: Number(layer.y) };
    sceneCanvas.setPointerCapture(event.pointerId);
    refreshLayerList();
  });
  sceneCanvas.addEventListener("pointermove", (event) => {
    if (!drag) return;
    const point = sceneCoordinates(event);
    const layer = scene.layers[selectedLayer];
    layer.x = Math.max(0, Math.min(63, drag.x + point.x - drag.point.x));
    layer.y = Math.max(0, Math.min(15, drag.y + point.y - drag.point.y));
    refreshLayerList();
  });
  sceneCanvas.addEventListener("pointerup", () => { drag = null; });
  sceneCanvas.addEventListener("pointercancel", () => { drag = null; });
}

async function init() {
  enhanceDropdowns();
  bindEvents();
  refreshLayerList();
  if (!window.__TAURI_INTERNALS__) {
    for (const button of document.querySelectorAll(
      "#start-button, #stop-button, #reconnect-button, [data-action], #orientation-button, #save-scene",
    )) {
      button.disabled = true;
    }
    log("Aperçu navigateur uniquement — les commandes du panneau sont désactivées.");
    animationFrame = requestAnimationFrame(animate);
    return;
  }
  try {
    scene = await invoke("get_scene");
    if (!scene.layers.length) selectedLayer = -1;
    else selectedLayer = Math.min(selectedLayer, scene.layers.length - 1);
    refreshLayerList();
    const state = await invoke("get_process_state");
    if (state.running) setStatus("En cours", "online");
    updateProcessState(state);
  } catch (error) {
    log(`Initialisation : ${error}`, "error");
  }
  await listen("panel-log", (event) => {
    log(event.payload);
    updatePreviewFromLog(event.payload);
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
  animationFrame = requestAnimationFrame(animate);
}

window.addEventListener("beforeunload", () => cancelAnimationFrame(animationFrame));
init();
