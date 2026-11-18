use serde::Serialize;
use serde_json::{json, Value};
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter, Manager, State};

#[derive(Default)]
struct BackendState {
    active: Arc<Mutex<Option<ActiveProcess>>>,
}

struct ActiveProcess {
    pid: u32,
    kind: String,
    stdin: Arc<Mutex<Option<std::process::ChildStdin>>>,
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct ProcessState {
    running: bool,
    kind: Option<String>,
    exit_code: Option<i32>,
}

fn get_config_dir(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app
        .path()
        .app_config_dir()
        .map_err(|err| format!("Impossible d’obtenir le dossier de configuration : {err}"))?;
    if !dir.exists() {
        fs::create_dir_all(&dir)
            .map_err(|err| format!("Impossible de créer {} : {err}", dir.display()))?;
    }
    Ok(dir)
}

fn get_project_dir() -> Option<PathBuf> {
    if let Ok(cwd) = std::env::current_dir() {
        if cwd.join("panel.py").is_file() {
            return Some(cwd);
        }
    }
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Some(parent) = manifest_dir.parent() {
        if parent.join("panel.py").is_file() {
            return Some(parent.to_path_buf());
        }
    }
    None
}

fn get_scene_path(app: &AppHandle) -> Result<PathBuf, String> {
    let config_dir = get_config_dir(app)?;
    let target = config_dir.join("scene.json");
    if !target.is_file() {
        if let Some(project) = get_project_dir() {
            let default_scene = project.join("scene.json");
            if default_scene.is_file() {
                let _ = fs::copy(&default_scene, &target);
            }
        }
    }
    Ok(target)
}

fn ensure_env_file(app: &AppHandle) -> Option<PathBuf> {
    if let Ok(config_dir) = get_config_dir(app) {
        let target = config_dir.join(".env");
        if !target.is_file() {
            if let Some(project) = get_project_dir() {
                let default_env = project.join(".env");
                if default_env.is_file() {
                    let _ = fs::copy(&default_env, &target);
                }
            }
        }
        if target.is_file() {
            return Some(target);
        }
    }
    None
}

fn load_env_vars(env_path: &PathBuf) -> Vec<(String, String)> {
    let mut vars = Vec::new();
    if let Ok(contents) = fs::read_to_string(env_path) {
        for line in contents.lines() {
            let trimmed = line.trim();
            if trimmed.is_empty() || trimmed.starts_with('#') {
                continue;
            }
            if let Some((key, value)) = trimmed.split_once('=') {
                let key = key.trim().to_string();
                let val = value.trim().trim_matches('"').trim_matches('\'').to_string();
                if !key.is_empty() {
                    vars.push((key, val));
                }
            }
        }
    }
    vars
}

fn find_in_path(cmd: &str) -> Option<PathBuf> {
    if let Some(paths) = std::env::var_os("PATH") {
        for path in std::env::split_paths(&paths) {
            let candidate = path.join(cmd);
            if candidate.is_file() {
                return Some(candidate);
            }
            #[cfg(windows)]
            {
                let candidate_exe = path.join(format!("{cmd}.exe"));
                if candidate_exe.is_file() {
                    return Some(candidate_exe);
                }
            }
        }
    }
    None
}

fn resolve_python(app: &AppHandle) -> Result<PathBuf, String> {
    // 1. Variable d'environnement PIXELPANEL_PYTHON
    if let Ok(val) = std::env::var("PIXELPANEL_PYTHON") {
        let p = PathBuf::from(val.trim());
        if p.is_file() {
            return Ok(p);
        }
    }

    // 2. Fichier config.json dans config_dir
    if let Ok(config_dir) = get_config_dir(app) {
        let config_file = config_dir.join("config.json");
        if config_file.is_file() {
            if let Ok(contents) = fs::read_to_string(&config_file) {
                if let Ok(json_val) = serde_json::from_str::<Value>(&contents) {
                    if let Some(custom_path) = json_val.get("python_path").and_then(Value::as_str) {
                        let p = PathBuf::from(custom_path.trim());
                        if p.is_file() {
                            return Ok(p);
                        }
                    }
                }
            }
        }
    }

    // 3. Venv local dans dossier projet
    if let Some(project) = get_project_dir() {
        let venv_py = project.join("venv/bin/python");
        if venv_py.is_file() {
            return Ok(venv_py);
        }
        let venv_py_win = project.join("venv/Scripts/python.exe");
        if venv_py_win.is_file() {
            return Ok(venv_py_win);
        }
    }

    // 4. À côté de current_exe
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            let venv_py = parent.join("venv/bin/python");
            if venv_py.is_file() {
                return Ok(venv_py);
            }
            let venv_py_win = parent.join("venv/Scripts/python.exe");
            if venv_py_win.is_file() {
                return Ok(venv_py_win);
            }
        }
    }

    // 5. python3 ou python dans PATH
    if let Some(path) = find_in_path("python3") {
        return Ok(path);
    }
    if let Some(path) = find_in_path("python") {
        return Ok(path);
    }

    let config_path_str = get_config_dir(app)
        .map(|d| d.join("config.json").display().to_string())
        .unwrap_or_else(|_| "config.json".to_string());

    Err(format!(
        "Interpréteur Python introuvable. Définissez la variable d’environnement PIXELPANEL_PYTHON ou le champ « python_path » dans {config_path_str}."
    ))
}

fn resolve_panel_script(app: &AppHandle) -> Result<PathBuf, String> {
    // 1. Variable d'environnement PIXELPANEL_SCRIPT
    if let Ok(val) = std::env::var("PIXELPANEL_SCRIPT") {
        let p = PathBuf::from(val.trim());
        if p.is_file() {
            return Ok(p);
        }
    }

    // 2. Dossier projet dev
    if let Some(project) = get_project_dir() {
        let script = project.join("panel.py");
        if script.is_file() {
            return Ok(script);
        }
    }

    // 3. Dans les ressources de l'application Tauri
    if let Ok(res_dir) = app.path().resource_dir() {
        let candidate = res_dir.join("panel.py");
        if candidate.is_file() {
            return Ok(candidate);
        }
    }

    // 4. À côté de current_exe ou dans resources/
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            let candidate = parent.join("panel.py");
            if candidate.is_file() {
                return Ok(candidate);
            }
            let res_candidate = parent.join("resources").join("panel.py");
            if res_candidate.is_file() {
                return Ok(res_candidate);
            }
        }
    }

    // 5. Dossier de travail actuel
    if let Ok(cwd) = std::env::current_dir() {
        let candidate = cwd.join("panel.py");
        if candidate.is_file() {
            return Ok(candidate);
        }
    }

    Err("Script panel.py introuvable. Définissez la variable d’environnement PIXELPANEL_SCRIPT ou placez le script à côté de l’application.".to_string())
}

const MAX_SCENE_JSON_BYTES: usize = 65_536;
const MAX_SCENE_LAYERS: usize = 50;

fn validate_scene(app: &AppHandle, scene: &Value) -> Result<(), String> {
    let layers = scene
        .get("layers")
        .and_then(Value::as_array)
        .ok_or_else(|| "La scène doit contenir une liste « layers ».".to_string())?;

    if layers.len() > MAX_SCENE_LAYERS {
        return Err(format!(
            "La scène contient trop de calques (maximum : {MAX_SCENE_LAYERS})."
        ));
    }

    let scene_str = serde_json::to_string(scene)
        .map_err(|error| format!("Scène JSON invalide : {error}"))?;

    if scene_str.len() > MAX_SCENE_JSON_BYTES {
        return Err(format!(
            "La scène est trop volumineuse (maximum : {MAX_SCENE_JSON_BYTES} octets)."
        ));
    }

    let python = resolve_python(app)?;
    let script = resolve_panel_script(app)?;
    let config_dir = get_config_dir(app)?;

    let mut cmd = Command::new(&python);
    cmd.arg("-u")
        .arg(&script)
        .arg("--validate-scene")
        .arg("--scene-json")
        .arg(&scene_str)
        .env("PYTHONUNBUFFERED", "1")
        .env("PIXELPANEL_CONFIG_DIR", &config_dir);

    if let Some(script_dir) = script.parent() {
        cmd.current_dir(script_dir);
    }
    if let Some(env_file) = ensure_env_file(app) {
        for (k, v) in load_env_vars(&env_file) {
            cmd.env(k, v);
        }
    }

    let output = cmd
        .output()
        .map_err(|error| format!("Impossible d’exécuter la validation : {error}"))?;

    if !output.status.success() {
        let err_msg = String::from_utf8_lossy(&output.stderr);
        let trimmed = err_msg.trim();
        return Err(if trimmed.is_empty() {
            "Validation de la scène échouée.".to_string()
        } else {
            trimmed.to_string()
        });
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

fn send_stop(stdin_lock: &Arc<Mutex<Option<std::process::ChildStdin>>>) {
    if let Ok(mut lock) = stdin_lock.lock() {
        if let Some(mut stdin) = lock.take() {
            let _ = stdin.write_all(b"stop\n");
            let _ = stdin.flush();
            drop(stdin);
        }
    }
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

    let python = resolve_python(&app)?;
    let script = resolve_panel_script(&app)?;
    let config_dir = get_config_dir(&app)?;

    let mut cmd = Command::new(&python);
    cmd.arg("-u")
        .arg(&script)
        .args(arguments)
        .env("PYTHONUNBUFFERED", "1")
        .env("PIXELPANEL_CONFIG_DIR", &config_dir)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    if let Some(script_dir) = script.parent() {
        cmd.current_dir(script_dir);
    }
    if let Some(env_file) = ensure_env_file(&app) {
        for (k, v) in load_env_vars(&env_file) {
            cmd.env(k, v);
        }
    }

    let mut child = cmd
        .spawn()
        .map_err(|error| format!("Impossible de lancer Python : {error}"))?;

    let pid = child.id();
    let stdout = child.stdout.take();
    let stderr = child.stderr.take();
    let child_stdin = child.stdin.take();
    let stdin_lock = Arc::new(Mutex::new(child_stdin));
    let process_kind = kind.to_string();

    *active = Some(ActiveProcess {
        pid,
        kind: process_kind.clone(),
        stdin: stdin_lock.clone(),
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
fn get_scene(app: AppHandle) -> Result<Value, String> {
    let path = get_scene_path(&app)?;
    match fs::read_to_string(&path) {
        Ok(contents) => {
            let scene: Value = serde_json::from_str(&contents)
                .map_err(|error| format!("Scène JSON invalide : {error}"))?;
            validate_scene(&app, &scene)?;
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
fn save_scene(app: AppHandle, scene: Value) -> Result<(), String> {
    validate_scene(&app, &scene)?;
    let path = get_scene_path(&app)?;
    let contents = serde_json::to_string_pretty(&scene)
        .map_err(|error| format!("Impossible d’encoder la scène : {error}"))?;
    fs::write(&path, format!("{contents}\n"))
        .map_err(|error| format!("Impossible d’enregistrer {} : {error}", path.display()))
}

#[tauri::command(rename_all = "camelCase")]
fn render_scene_preview(app: AppHandle, scene: Value) -> Result<String, String> {
    validate_scene(&app, &scene)?;
    let python = resolve_python(&app)?;
    let script = resolve_panel_script(&app)?;
    let config_dir = get_config_dir(&app)?;

    let scene_str = serde_json::to_string(&scene)
        .map_err(|error| format!("Erreur d’encodage JSON : {error}"))?;

    let mut cmd = Command::new(&python);
    cmd.arg("-u")
        .arg(&script)
        .arg("--render-once")
        .arg("--format")
        .arg("base64")
        .arg("--scene-json")
        .arg(&scene_str)
        .env("PYTHONUNBUFFERED", "1")
        .env("PIXELPANEL_CONFIG_DIR", &config_dir);

    if let Some(script_dir) = script.parent() {
        cmd.current_dir(script_dir);
    }
    if let Some(env_file) = ensure_env_file(&app) {
        for (k, v) in load_env_vars(&env_file) {
            cmd.env(k, v);
        }
    }

    let output = cmd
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
    let scene_file_path = get_scene_path(&app)?;
    if display == "scene" {
        let scene = scene.ok_or_else(|| "La scène personnalisée est absente.".to_string())?;
        validate_scene(&app, &scene)?;
        let contents = serde_json::to_string_pretty(&scene)
            .map_err(|error| format!("Impossible d’encoder la scène : {error}"))?;
        fs::write(&scene_file_path, format!("{contents}\n"))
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
            scene_file_path.to_string_lossy().to_string(),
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
    send_stop(&process.stdin);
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
            send_stop(&process.stdin);
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .setup(|app| {
            let handle = app.handle();
            let _ = get_scene_path(handle);
            let _ = ensure_env_file(handle);
            Ok(())
        })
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