fn main() {
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "open_desktop_logs",
            "open_external_url",
            "desktop_set_window_theme",
            "quit_app",
            "retry_sidecar",
            "save_blob_export",
            "desktop_updater_state",
            "desktop_check_update",
            "desktop_install_update",
        ]),
    ))
    .expect("failed to run tauri-build");
}
