mod downloads;
mod handshake;
mod logging;
mod process;
mod runtime;
mod sidecar;
mod updater;
mod urls;

use sidecar::{spawn_sidecar, stop_sidecar, wait_ready, SharedSidecar};
use std::{
    collections::{BTreeSet, HashMap},
    fs,
    path::PathBuf,
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc, Mutex,
    },
    time::{Duration, SystemTime},
};
use tauri::{
    menu::{Menu, MenuItem, MenuItemKind, Submenu},
    webview::{DownloadEvent, NewWindowResponse, PermissionKind, PermissionResponse},
    AppHandle, Manager, RunEvent, Theme, WebviewUrl, WebviewWindowBuilder,
};
use tauri_plugin_dialog::DialogExt;
use urls::{navigation_action, sanitize_file_name, validated_external_url, NavigationAction};

struct ShellState {
    sidecar: Mutex<Option<SharedSidecar>>,
    origins: Arc<Mutex<BTreeSet<String>>>,
    start_mutex: Mutex<()>,
    generation: AtomicU64,
}

fn fail(window: &tauri::WebviewWindow, message: impl AsRef<str>) {
    let escaped =
        serde_json::to_string(message.as_ref()).unwrap_or_else(|_| "\"startup failed\"".into());
    let _ = window.eval(format!(
        "window.__learnerStudioShowError&&window.__learnerStudioShowError({escaped})"
    ));
}

fn ready_timeout_from_value(value: Option<String>) -> Duration {
    value
        .and_then(|value| value.parse::<u64>().ok())
        .filter(|seconds| *seconds > 0)
        .map(Duration::from_secs)
        .unwrap_or_else(|| Duration::from_secs(210))
}

fn ready_timeout() -> Duration {
    ready_timeout_from_value(std::env::var("LEARNER_STUDIO_READY_TIMEOUT_SECS").ok())
}

fn take_sidecar(app: &AppHandle) -> Option<SharedSidecar> {
    app.state::<ShellState>().sidecar.lock().unwrap().take()
}

fn take_matching_arc<T>(slot: &Mutex<Option<Arc<T>>>, captured: &Arc<T>) -> Option<Arc<T>> {
    let mut slot = slot.lock().unwrap();
    let matches = slot
        .as_ref()
        .is_some_and(|current| Arc::ptr_eq(current, captured));
    if matches {
        slot.take()
    } else {
        None
    }
}

pub(crate) fn stop_current_sidecar(app: &AppHandle) {
    let state = app.state::<ShellState>();
    let _start_guard = state.start_mutex.lock().unwrap();
    state.generation.fetch_add(1, Ordering::SeqCst);
    if let Some(sidecar) = take_sidecar(app) {
        stop_sidecar(sidecar);
    }
}

pub(crate) fn start_runtime(app: AppHandle) -> Result<(), String> {
    let state_app = app.clone();
    let state = state_app.state::<ShellState>();
    let _start_guard = state.start_mutex.lock().unwrap();
    start_runtime_locked(app)
}

fn start_runtime_locked(app: AppHandle) -> Result<(), String> {
    let generation = app
        .state::<ShellState>()
        .generation
        .fetch_add(1, Ordering::SeqCst)
        + 1;
    let sidecar = Arc::new(Mutex::new(spawn_sidecar()?));
    let (ready_path, log_path) = {
        let guard = sidecar.lock().unwrap();
        (guard.ready_path.clone(), guard.log_path.clone())
    };
    app.state::<ShellState>()
        .sidecar
        .lock()
        .unwrap()
        .replace(sidecar.clone());
    let handle = app.clone();
    std::thread::spawn(move || {
        let Some(window) = handle.get_webview_window("main") else {
            return;
        };
        let monitor = sidecar.clone();
        let result = wait_ready(
            &ready_path,
            sidecar::health_ok,
            move || sidecar::sidecar_exited(&monitor),
            ready_timeout(),
        );
        if handle
            .state::<ShellState>()
            .generation
            .load(Ordering::SeqCst)
            != generation
        {
            return;
        }
        match result {
            Ok(ready) => {
                {
                    let shell_state = handle.state::<ShellState>();
                    let mut origins = shell_state.origins.lock().unwrap();
                    *origins = ready.allowed_origins.clone();
                }
                if let Err(error) = window.navigate(ready.bootstrap_url.clone()) {
                    fail(&window, error.to_string());
                } else {
                    logging::append_log(
                        &log_path,
                        "backend health validated; navigated to loopback bootstrap URL (credential omitted)",
                    );
                }
            }
            Err(error) => {
                logging::append_log(&log_path, &format!("startup failed: {error}"));
                let shell_state = handle.state::<ShellState>();
                if let Some(failed_sidecar) = take_matching_arc(&shell_state.sidecar, &sidecar) {
                    logging::append_log(&log_path, "stopping sidecar after startup failure");
                    stop_sidecar(failed_sidecar);
                }
                // A retry can finish starting while the failed tree stops.
                let _start_guard = shell_state.start_mutex.lock().unwrap();
                if shell_state.generation.load(Ordering::SeqCst) == generation {
                    fail(&window, format!("{error}\nLog: {}", log_path.display()));
                }
            }
        }
    });
    Ok(())
}

#[tauri::command]
async fn retry_sidecar(app: AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let state_app = app.clone();
        let state = state_app.state::<ShellState>();
        let _start_guard = state.start_mutex.lock().unwrap();
        state.generation.fetch_add(1, Ordering::SeqCst);
        if let Some(sidecar) = take_sidecar(&app) {
            stop_sidecar(sidecar);
        }
        start_runtime_locked(app)
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn quit_app(app: AppHandle) -> Result<(), String> {
    let cleanup_app = app.clone();
    tauri::async_runtime::spawn_blocking(move || stop_current_sidecar(&cleanup_app))
        .await
        .map_err(|error| error.to_string())?;
    app.exit(0);
    Ok(())
}

#[tauri::command]
fn open_desktop_logs() -> Result<(), String> {
    let path = logging::log_dir_for_home(&sidecar::data_home());
    fs::create_dir_all(&path).map_err(|e| e.to_string())?;
    tauri_plugin_opener::open_path(path.to_string_lossy().as_ref(), None::<&str>)
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    let url = validated_external_url(&url)?;
    tauri_plugin_opener::open_url(url.as_str(), None::<&str>).map_err(|e| e.to_string())
}

fn native_window_theme(theme: &str) -> Result<Theme, String> {
    match theme {
        "light" => Ok(Theme::Light),
        "dark" => Ok(Theme::Dark),
        _ => Err("theme must be either light or dark".to_string()),
    }
}

#[tauri::command]
fn desktop_set_window_theme(window: tauri::WebviewWindow, theme: String) -> Result<(), String> {
    let theme = native_window_theme(&theme)?;
    window
        .set_theme(Some(theme))
        .map_err(|error| error.to_string())
}

fn temp_download_path(url: &url::Url) -> (PathBuf, String) {
    let unique = SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| duration.as_nanos())
        .unwrap_or_default();
    let file_name = sanitize_file_name(&downloads::file_name_from_url(url));
    let path = std::env::temp_dir().join(format!(
        "learner-studio-{}-{}-{}",
        std::process::id(),
        unique,
        file_name
    ));
    (path, file_name)
}

fn open_external(url: &url::Url) {
    let _ = tauri_plugin_opener::open_url(url.as_str(), None::<&str>);
}

fn navigation_allowed(url: &url::Url, origins: &Arc<Mutex<BTreeSet<String>>>) -> bool {
    let action = navigation_action(url, &origins.lock().unwrap());
    if action == NavigationAction::OpenExternal {
        open_external(url);
    }
    action == NavigationAction::AllowInPlace
}

fn install_menu(app: &AppHandle) -> tauri::Result<()> {
    let menu = Menu::default(app)?;
    let reload = MenuItem::with_id(
        app,
        "learner-studio-reload",
        "Reload",
        true,
        Some("CmdOrControl+R"),
    )?;
    let quit = MenuItem::with_id(
        app,
        "learner-studio-quit",
        "Quit Learner Studio",
        true,
        Some("CmdOrControl+Q"),
    )?;
    let mut added_to_view = false;
    for item in menu.items()? {
        if let MenuItemKind::Submenu(submenu) = item {
            for child in submenu.items()? {
                if let MenuItemKind::Predefined(predefined) = &child {
                    let text = predefined.text()?;
                    if text.starts_with("Quit") || text.starts_with("退出") {
                        submenu.remove(&child)?;
                        submenu.append(&quit)?;
                    }
                }
            }
            if submenu.text()? == "View" {
                submenu.append(&reload)?;
                added_to_view = true;
            }
        }
    }
    if !added_to_view {
        let view = Submenu::with_items(app, "View", true, &[&reload])?;
        menu.insert(&view, 2)?;
    }
    app.set_menu(menu).map(|_| ())
}

fn blob_export_script() -> &'static str {
    r#"
(() => {
  if (window.__learnerStudioExportBridge) return;
  window.__learnerStudioExportBridge = true;
  const objectBlobs = new Map();
  const createObjectURL = URL.createObjectURL.bind(URL);
  const revokeObjectURL = URL.revokeObjectURL.bind(URL);
  URL.createObjectURL = (blob) => {
    const objectUrl = createObjectURL(blob);
    if (blob instanceof Blob) objectBlobs.set(objectUrl, blob);
    return objectUrl;
  };
  URL.revokeObjectURL = (objectUrl) => {
    objectBlobs.delete(objectUrl);
    revokeObjectURL(objectUrl);
  };
  const blobBytes = async (blob) => new Uint8Array(await blob.arrayBuffer());
  const exportAnchor = (anchor) => {
    if (!anchor || !anchor.hasAttribute('download') || !anchor.href || !anchor.href.startsWith('blob:')) return false;
    const blob = objectBlobs.get(anchor.href);
    const api = window.__TAURI__ && window.__TAURI__.core;
    if (!blob || !api || typeof api.invoke !== 'function') return false;
    (async () => {
      try {
        await api.invoke('save_blob_export', await blobBytes(blob), {
          headers: { 'x-file-name': encodeURIComponent(anchor.download || 'export') },
        });
      } catch (error) {
        console.error('Learner Studio export failed', error);
      }
    })();
    return true;
  };
  const openExternalAnchor = (anchor) => {
    if (!anchor || !anchor.href) return false;
    const api = window.__TAURI__ && window.__TAURI__.core;
    if (!api || typeof api.invoke !== 'function') return false;
    let url;
    try { url = new URL(anchor.href); } catch { return false; }
    const protocol = url.protocol.toLowerCase();
    const host = url.hostname.toLowerCase();
    const loopback = host === 'localhost' || host.endsWith('.localhost') || host === '[::1]' || /^127(?:\.\d{1,3}){3}$/.test(host);
    const external = ((protocol === 'http:' || protocol === 'https:') && !loopback) || protocol === 'mailto:' || protocol === 'tel:';
    if (!external) return false;
    (async () => {
      try {
        await api.invoke('open_external_url', { url: anchor.href });
      } catch (error) {
        console.error('Learner Studio external link failed', error);
      }
    })();
    return true;
  };
  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function (...args) {
    if (exportAnchor(this) || openExternalAnchor(this)) return;
    return click.apply(this, args);
  };
  window.addEventListener('click', (event) => {
    const anchor = event.target && event.target.closest ? event.target.closest('a[href]') : null;
    if (exportAnchor(anchor) || openExternalAnchor(anchor)) event.preventDefault();
  }, true);
})();
"#
}

pub fn run() {
    let mut context = tauri::generate_context!();
    updater::apply_loopback_override_to_config(context.config_mut());
    let updater_config = updater::resolve_runtime_updater_config(context.config());
    let current_version = context
        .config()
        .version
        .clone()
        .unwrap_or_else(|| env!("CARGO_PKG_VERSION").to_string());
    let origins = Arc::new(Mutex::new(BTreeSet::new()));
    let navigation_origins = origins.clone();
    let new_window_origins = origins.clone();
    let downloads = Arc::new(Mutex::new(HashMap::<String, (PathBuf, String)>::new()));
    let downloads_for_window = downloads.clone();

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(ShellState {
            sidecar: Mutex::new(None),
            origins,
            start_mutex: Mutex::new(()),
            generation: AtomicU64::new(0),
        })
        .manage(updater::DesktopUpdaterState::new(
            updater_config,
            current_version,
        ))
        .invoke_handler(tauri::generate_handler![
            retry_sidecar,
            quit_app,
            open_desktop_logs,
            open_external_url,
            desktop_set_window_theme,
            downloads::save_blob_export,
            updater::desktop_updater_state,
            updater::desktop_check_update,
            updater::desktop_install_update
        ])
        .on_menu_event(|app, event| {
            if event.id() == "learner-studio-reload" {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.reload();
                }
            } else if event.id() == "learner-studio-quit" {
                let app = app.clone();
                tauri::async_runtime::spawn(async move {
                    let _ = quit_app(app).await;
                });
            }
        })
        .setup(move |app| {
            install_menu(app.handle())?;
            let window =
                WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                    .title("Learner Studio")
                    .inner_size(1280.0, 820.0)
                    .min_inner_size(960.0, 640.0)
                    .center()
                    .disable_drag_drop_handler()
                    .enable_clipboard_access()
                    .on_permission_request(|_, kind| match kind {
                        PermissionKind::Microphone => PermissionResponse::Allow,
                        _ => PermissionResponse::Default,
                    })
                    .on_navigation(move |url| navigation_allowed(url, &navigation_origins))
                    .on_new_window(move |url, _features| {
                        if navigation_action(&url, &new_window_origins.lock().unwrap())
                            == NavigationAction::OpenExternal
                        {
                            open_external(&url);
                        }
                        NewWindowResponse::Deny
                    })
                    .on_download(move |webview, event| {
                        match event {
                            DownloadEvent::Requested { url, destination } => {
                                if !downloads::should_handle_native_download(&url) {
                                    return false;
                                }
                                let (path, file_name) = temp_download_path(&url);
                                *destination = path.clone();
                                downloads_for_window
                                    .lock()
                                    .unwrap()
                                    .insert(url.to_string(), (path, file_name));
                            }
                            DownloadEvent::Finished { url, path, success } => {
                                let tracked = downloads_for_window
                                    .lock()
                                    .unwrap()
                                    .remove(&url.to_string());
                                let (source, filename) = if let Some((source, file_name)) = tracked
                                {
                                    (Some(source), file_name)
                                } else {
                                    (
                                        path,
                                        sanitize_file_name(&downloads::file_name_from_url(&url)),
                                    )
                                };
                                if success {
                                    if let Some(source) = source.filter(|path| path.exists()) {
                                        webview
                                            .app_handle()
                                            .dialog()
                                            .file()
                                            .set_file_name(&filename)
                                            .save_file(move |target| {
                                                std::thread::spawn(move || {
                                                    if let Some(target) =
                                                        target.and_then(|path| path.into_path().ok())
                                                    {
                                                        if let Err(error) = fs::copy(&source, target)
                                                        {
                                                            eprintln!(
                                                                "Learner Studio download copy failed: {error}"
                                                            );
                                                        }
                                                    }
                                                    let _ = fs::remove_file(&source);
                                                });
                                            });
                                    }
                                } else if let Some(source) = source {
                                    let _ = fs::remove_file(source);
                                }
                            }
                            _ => {}
                        }
                        true
                    })
                    .initialization_script(blob_export_script())
                    .build()?;
            if let Err(error) = start_runtime(app.handle().clone()) {
                fail(&window, error);
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if matches!(event, tauri::WindowEvent::CloseRequested { .. }) {
                stop_current_sidecar(window.app_handle());
            }
        })
        .build(context)
        .expect("error while building Learner Studio");

    app.run(|handle, event| {
        if matches!(event, RunEvent::ExitRequested { .. }) {
            stop_current_sidecar(handle);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ready_timeout_defaults_to_210_seconds_and_honours_positive_override() {
        assert_eq!(ready_timeout_from_value(None), Duration::from_secs(210));
        assert_eq!(
            ready_timeout_from_value(Some("240".into())),
            Duration::from_secs(240)
        );
    }

    #[test]
    fn ready_timeout_rejects_empty_zero_and_non_numeric_override() {
        for input in ["", "0", "soon"] {
            assert_eq!(
                ready_timeout_from_value(Some(input.into())),
                Duration::from_secs(210),
                "{input}"
            );
        }
    }

    #[test]
    fn take_matching_arc_takes_only_the_captured_sidecar_identity() {
        let slot = Mutex::new(None);
        let captured = Arc::new(1_u8);
        let newer_retry = Arc::new(2_u8);

        assert!(take_matching_arc(&slot, &captured).is_none());

        slot.lock().unwrap().replace(newer_retry.clone());
        assert!(take_matching_arc(&slot, &captured).is_none());
        assert!(Arc::ptr_eq(
            slot.lock().unwrap().as_ref().unwrap(),
            &newer_retry
        ));

        slot.lock().unwrap().replace(captured.clone());
        let taken = take_matching_arc(&slot, &captured).unwrap();
        assert!(Arc::ptr_eq(&taken, &captured));
        assert!(slot.lock().unwrap().is_none());
    }

    #[test]
    fn native_window_theme_accepts_light_and_dark() {
        assert_eq!(native_window_theme("light").unwrap(), Theme::Light);
        assert_eq!(native_window_theme("dark").unwrap(), Theme::Dark);
    }

    #[test]
    fn native_window_theme_rejects_other_values() {
        for input in ["", "Light", "glass", "system", "dark\0"] {
            assert!(native_window_theme(input).is_err(), "{input}");
        }
    }
}
