use serde::Serialize;
use serde_json::{json, Value};
use std::fs;
use std::io::{BufRead, BufReader, Read};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, Manager, State};

#[derive(Default)]
struct BackendState {
    active: Arc<Mutex<Option<ActiveProcess>>>,
}

#[derive(Clone)]
struct ActiveProcess {
    pid: u32,
    kind: String,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct ProcessState {
    running: bool,
    kind: Option<String>,
    exit_code: Option<i32>,
}

fn project_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri doit se trouver dans le dossier du projet")
        .to_path_buf()
}

fn scene_path() -> PathBuf {
    project_dir().join("scene.json")
}

fn validate_scene(scene: &Value) -> Result<(), String> {
    let layers = scene
        .get("layers")
        .and_then(Value::as_array)
        .ok_or_else(|| "La scène doit contenir une liste « layers ».".to_string())?;
    let valid_types = [
        "text",
        "clock",
        "discord_members",
        "discord_online",
        "tiktok_followers",
        "btc_logo",
    ];

    for (index, layer) in layers.iter().enumerate() {
        let label = format!("Calque {} : ", index + 1);
        let layer_type = layer
            .get("type")
            .and_then(Value::as_str)
            .ok_or_else(|| format!("{label}type manquant."))?;
        if !valid_types.contains(&layer_type) {
            return Err(format!("{label}type inconnu « {layer_type} »."));
        }
        for axis in ["x", "y"] {
            let value = layer
                .get(axis)
                .and_then(Value::as_u64)
                .ok_or_else(|| format!("{label}position {axis} invalide."))?;
            let maximum = if axis == "x" { 63 } else { 15 };
            if value > maximum {
                return Err(format!("{label}{axis} doit être compris entre 0 et {maximum}."));
            }
        }
        if layer_type != "btc_logo" {
            let color = layer
                .get("color")
                .and_then(Value::as_str)
                .unwrap_or("#00ff40");
            let valid_hex = color.len() == 7
                && color.starts_with('#')
                && color[1..].chars().all(|character| character.is_ascii_hexdigit());
            if !valid_hex {
                return Err(format!("{label}couleur hexadécimale invalide."));
            }
            if let Some(size) = layer.get("font_size") {
                let size = size
                    .as_u64()
                    .ok_or_else(|| format!("{label}taille de police invalide."))?;
                if !(4..=16).contains(&size) {
                    return Err(format!("{label}taille de police hors limites (4–16)."));
                }
            }
            if layer_type == "text"
                && layer.get("text").is_some_and(|text| !text.is_string())
            {
                return Err(format!("{label}texte invalide."));
            }
        }
    }
    Ok(())
}

fn emit_process(app: &AppHandle, running: bool, kind: Option<String>, exit_code: Option<i32>) {
    let _ = app.emit(
        "panel-process",
        ProcessState {
            running,
            kind,
            exit_code,
        },
    );
}

const EVENT_PREFIX: &str = "@@EVENT ";

fn forward_output<R: Read + Send + 'static>(app: AppHandle, stream: R) {
    std::thread::spawn(move || {
        for line in BufReader::new(stream).lines() {
            match line {
                Ok(line) => {
                    if let Some(payload_str) = line.strip_prefix(EVENT_PREFIX) {
                        match serde_json::from_str::<Value>(payload_str) {
                            Ok(payload) => {
                                let _ = app.emit("panel-event", payload);
                            }
                            Err(error) => {
                                let _ = app.emit(
                                    "panel-log",
                                    format!("Erreur JSON événement ({error}) : {line}"),
                                );
                            }
                        }
                    } else {
                        let _ = app.emit("panel-log", line);
                    }
                }
                Err(error) => {
                    let _ = app.emit(
                        "panel-log",
                        format!("Erreur de lecture du processus : {error}"),
                    );
                    break;
                }
            }
        }
    });
}

fn launch_process(
    app: AppHandle,
    state: &BackendState,
    arguments: &[String],
    kind: &str,
) -> Result<(), String> {
    let mut active = state
        .active
        .lock()
        .map_err(|_| "État du processus indisponible.".to_string())?;
    if let Some(current) = active.as_ref() {
        return Err(format!(
            "Une commande panneau est déjà en cours (PID {}).",
            current.pid
        ));
    }

    let project = project_dir();
    let python = project.join("venv/bin/python");
    let script = project.join("panel.py");
    if !python.is_file() {
        return Err(format!(
            "Python du venv introuvable : {}",
            python.display()
        ));
    }
    if !script.is_file() {
        return Err(format!("Script du panneau introuvable : {}", script.display()));
    }

    let mut child = Command::new(&python)
        .arg("-u")
        .arg(&script)
        .args(arguments)
        .current_dir(&project)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|error| format!("Impossible de lancer Python : {error}"))?;

    let pid = child.id();
    let stdout = child.stdout.take();
    let stderr = child.stderr.take();
    let process_kind = kind.to_string();
    *active = Some(ActiveProcess {
        pid,
        kind: process_kind.clone(),
    });
    drop(active);

    if let Some(stdout) = stdout {
        forward_output(app.clone(), stdout);
    }
    if let Some(stderr) = stderr {
        forward_output(app.clone(), stderr);
    }

    emit_process(&app, true, Some(process_kind), None);
    let monitor_app = app.clone();
    let monitor_state = state.active.clone();
    std::thread::spawn(move || {
        let status = child.wait();
        let exit_code = status.ok().and_then(|status| status.code());
        if let Ok(mut active) = monitor_state.lock() {
            if active.as_ref().is_some_and(|process| process.pid == pid) {
                *active = None;
            }
        }
        emit_process(&monitor_app, false, None, exit_code);
    });
    Ok(())
}

fn validate_brightness(brightness: u8) -> Result<(), String> {
    if brightness > 100 {
        Err("La luminosité doit être comprise entre 0 et 100.".to_string())
    } else {
        Ok(())
    }
}

#[tauri::command]
fn get_scene() -> Result<Value, String> {
    let path = scene_path();
    match fs::read_to_string(&path) {
        Ok(contents) => {
            let scene: Value = serde_json::from_str(&contents)
                .map_err(|error| format!("Scène JSON invalide : {error}"))?;
            validate_scene(&scene)?;
            Ok(scene)
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(json!({
            "name": "Scène BreakTheCode",
            "layers": [
                { "type": "btc_logo", "x": 1, "y": 1 },
                {
                    "type": "discord_members",
                    "x": 25,
                    "y": 4,
                    "font_size": 12,
                    "color": "#00ff40"
                }
            ]
        })),
        Err(error) => Err(format!("Impossible de lire {} : {error}", path.display())),
    }
}

#[tauri::command]
fn save_scene(scene: Value) -> Result<(), String> {
    validate_scene(&scene)?;
    let path = scene_path();
    let contents = serde_json::to_string_pretty(&scene)
        .map_err(|error| format!("Impossible d’encoder la scène : {error}"))?;
    fs::write(&path, format!("{contents}\n"))
        .map_err(|error| format!("Impossible d’enregistrer {} : {error}", path.display()))
}

#[tauri::command(rename_all = "camelCase")]
fn render_scene_preview(scene: Value) -> Result<String, String> {
    validate_scene(&scene)?;
    let project = project_dir();
    let python = project.join("venv/bin/python");
    let script = project.join("panel.py");
    if !python.is_file() {
        return Err(format!("Python du venv introuvable : {}", python.display()));
    }
    if !script.is_file() {
        return Err(format!("Script du panneau introuvable : {}", script.display()));
    }

    let scene_str = serde_json::to_string(&scene)
        .map_err(|error| format!("Erreur d’encodage JSON : {error}"))?;

    let output = Command::new(&python)
        .arg("-u")
        .arg(&script)
        .arg("--render-once")
        .arg("--format")
        .arg("base64")
        .arg("--scene-json")
        .arg(&scene_str)
        .current_dir(&project)
        .output()
        .map_err(|error| format!("Impossible d’exécuter Python : {error}"))?;

    if !output.status.success() {
        let err_msg = String::from_utf8_lossy(&output.stderr);
        return Err(format!("Erreur lors du rendu : {err_msg}"));
    }

    let b64 = String::from_utf8(output.stdout)
        .map_err(|error| format!("Sortie base64 non UTF-8 : {error}"))?;

    Ok(b64.trim().to_string())
}

#[tauri::command(rename_all = "camelCase")]
fn start_panel(
    app: AppHandle,
    state: State<'_, BackendState>,
    display: String,
    brightness: u8,
    animation_style: String,
    animation_speed_ms: u16,
    scene: Option<Value>,
) -> Result<(), String> {
    validate_brightness(brightness)?;
    if !["clock", "members", "tiktok", "both", "all", "scene"].contains(&display.as_str()) {
        return Err("Mode d’affichage invalide.".to_string());
    }
    if !["pulse_scan", "pulse", "scan", "static"].contains(&animation_style.as_str()) {
        return Err("Style d’animation invalide.".to_string());
    }
    if !(40..=1000).contains(&animation_speed_ms) {
        return Err("La vitesse doit être comprise entre 40 et 1000 ms.".to_string());
    }
    if display == "scene" {
        let scene = scene.ok_or_else(|| "La scène personnalisée est absente.".to_string())?;
        validate_scene(&scene)?;
        let contents = serde_json::to_string_pretty(&scene)
            .map_err(|error| format!("Impossible d’encoder la scène : {error}"))?;
        fs::write(scene_path(), format!("{contents}\n"))
            .map_err(|error| format!("Impossible d’enregistrer la scène : {error}"))?;
    }

    let mut arguments = vec![
        "--display".to_string(),
        display,
        "--brightness".to_string(),
        brightness.to_string(),
        "--animation-style".to_string(),
        animation_style,
        "--animation-speed-ms".to_string(),
        animation_speed_ms.to_string(),
        "--preview-stream".to_string(),
    ];
    if arguments[1] == "scene" {
        arguments.extend([
            "--scene-file".to_string(),
            scene_path().to_string_lossy().to_string(),
        ]);
    }
    launch_process(app, &state, &arguments, "display")
}

#[tauri::command(rename_all = "camelCase")]
fn run_panel_action(
    app: AppHandle,
    state: State<'_, BackendState>,
    action: String,
    brightness: u8,
    orientation: u8,
) -> Result<(), String> {
    validate_brightness(brightness)?;
    let valid_actions = [
        "power_on",
        "power_off",
        "brightness",
        "orientation",
        "test_pattern",
        "reconnect",
    ];
    if !valid_actions.contains(&action.as_str()) {
        return Err("Commande matérielle inconnue.".to_string());
    }
    if orientation > 3 {
        return Err("L’orientation doit être comprise entre 0 et 3.".to_string());
    }
    let mut arguments = vec![
        "--action".to_string(),
        action,
        "--brightness".to_string(),
        brightness.to_string(),
    ];
    if arguments[1] == "orientation" {
        arguments.extend(["--orientation".to_string(), orientation.to_string()]);
    }
    launch_process(app, &state, &arguments, "action")
}

#[tauri::command]
fn stop_panel(state: State<'_, BackendState>) -> Result<(), String> {
    let active = state
        .active
        .lock()
        .map_err(|_| "État du processus indisponible.".to_string())?;
    let process = active
        .as_ref()
        .ok_or_else(|| "Aucun processus panneau n’est en cours.".to_string())?;
    let result = unsafe { libc::kill(process.pid as libc::pid_t, libc::SIGINT) };
    if result == -1 {
        return Err(format!(
            "Impossible d’interrompre le processus {} : {}",
            process.pid,
            std::io::Error::last_os_error()
        ));
    }
    Ok(())
}

#[tauri::command]
fn get_process_state(state: State<'_, BackendState>) -> Result<ProcessState, String> {
    let active = state
        .active
        .lock()
        .map_err(|_| "État du processus indisponible.".to_string())?;
    Ok(match active.as_ref() {
        Some(process) => ProcessState {
            running: true,
            kind: Some(process.kind.clone()),
            exit_code: None,
        },
        None => ProcessState {
            running: false,
            kind: None,
            exit_code: None,
        },
    })
}

fn request_stop(state: &BackendState) {
    if let Ok(active) = state.active.lock() {
        if let Some(process) = active.as_ref() {
            unsafe {
                libc::kill(process.pid as libc::pid_t, libc::SIGINT);
            }
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(BackendState::default())
        .invoke_handler(tauri::generate_handler![
            get_scene,
            save_scene,
            render_scene_preview,
            start_panel,
            run_panel_action,
            stop_panel,
            get_process_state
        ])
        .on_window_event(|window, event| {
            if matches!(event, tauri::WindowEvent::CloseRequested { .. }) {
                request_stop(&window.state::<BackendState>());
            }
        })
        .run(tauri::generate_context!())
        .expect("Erreur au démarrage de l’application Tauri");
}
