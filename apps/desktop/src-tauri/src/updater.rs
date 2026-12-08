use std::{
    env, fs,
    future::Future,
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

#[cfg(any(target_os = "macos", test))]
use std::ffi::OsString;
#[cfg(target_os = "macos")]
use std::process::Command;

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};
use tauri_plugin_updater::{Error as UpdaterError, Update, UpdaterExt};
use url::Url;

use crate::urls::{is_loopback_http_url, validated_external_url};

pub const UPDATER_EVENT: &str = "learner-studio://updater-state";
const MANIFEST_URL_ENV: &str = "LEARNER_STUDIO_UPDATER_MANIFEST_URL";
const PUBKEY_ENV: &str = "LEARNER_STUDIO_UPDATER_PUBKEY";
const UNCONFIGURED_REASON: &str = "official_release_source_not_configured";
const CHECK_TIMEOUT: Duration = Duration::from_secs(15);
const CONNECT_TIMEOUT: Duration = Duration::from_secs(15);
const READ_TIMEOUT: Duration = Duration::from_secs(30);

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DesktopUpdaterPhase {
    Idle,
    Checking,
    UpToDate,
    Available,
    Downloading,
    Verifying,
    Installing,
    Restarting,
    Error,
}

impl DesktopUpdaterPhase {
    fn as_str(self) -> &'static str {
        match self {
            Self::Idle => "idle",
            Self::Checking => "checking",
            Self::UpToDate => "up_to_date",
            Self::Available => "available",
            Self::Downloading => "downloading",
            Self::Verifying => "verifying",
            Self::Installing => "installing",
            Self::Restarting => "restarting",
            Self::Error => "error",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub struct DesktopUpdaterUpdateInfo {
    pub version: String,
    pub current_version: String,
    pub pub_date: Option<String>,
    pub notes: Option<String>,
    pub target: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub struct DesktopUpdaterProgress {
    pub downloaded_bytes: u64,
    pub total_bytes: Option<u64>,
    pub percent: Option<u8>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub struct DesktopUpdaterErrorInfo {
    pub code: String,
    pub message: String,
    pub retryable: bool,
    pub manual_url: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub struct DesktopUpdaterSnapshot {
    pub runtime: String,
    pub configured: bool,
    pub unconfigured_reason: Option<String>,
    pub current_version: String,
    pub phase: DesktopUpdaterPhase,
    pub checked_at: Option<String>,
    pub update: Option<DesktopUpdaterUpdateInfo>,
    pub progress: Option<DesktopUpdaterProgress>,
    pub error: Option<DesktopUpdaterErrorInfo>,
    pub releases_url: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResolvedUpdaterConfig {
    pub endpoints: Vec<Url>,
    pub pubkey: String,
    pub releases_url: Option<String>,
    pub loopback_override: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UpdaterConfigResolution {
    pub configured: Option<ResolvedUpdaterConfig>,
    pub unconfigured_reason: Option<String>,
    pub invalid_message: Option<String>,
    pub releases_url: Option<String>,
}

impl UpdaterConfigResolution {
    fn invalid(message: String, releases_url: Option<String>) -> Self {
        Self {
            configured: None,
            unconfigured_reason: Some("invalid_updater_configuration".to_string()),
            invalid_message: Some(message),
            releases_url,
        }
    }

    fn unconfigured(releases_url: Option<String>) -> Self {
        Self {
            configured: None,
            unconfigured_reason: Some(UNCONFIGURED_REASON.to_string()),
            invalid_message: None,
            releases_url,
        }
    }

    fn configured(config: ResolvedUpdaterConfig) -> Self {
        Self {
            releases_url: config.releases_url.clone(),
            configured: Some(config),
            unconfigured_reason: None,
            invalid_message: None,
        }
    }
}

fn plugin_string<'a>(plugin: Option<&'a serde_json::Value>, key: &str) -> Option<&'a str> {
    plugin
        .and_then(serde_json::Value::as_object)
        .and_then(|object| object.get(key))
        .and_then(serde_json::Value::as_str)
}

fn plugin_endpoints(plugin: Option<&serde_json::Value>) -> Vec<String> {
    plugin
        .and_then(serde_json::Value::as_object)
        .and_then(|object| object.get("endpoints"))
        .and_then(serde_json::Value::as_array)
        .map(|endpoints| {
            endpoints
                .iter()
                .filter_map(serde_json::Value::as_str)
                .map(str::to_string)
                .collect()
        })
        .unwrap_or_default()
}

fn validated_https_releases_url(input: &str) -> Result<String, String> {
    let url = validated_external_url(input)?;
    if url.scheme() != "https" {
        return Err(format!("updater releasesUrl must use https: {input}"));
    }
    Ok(url.to_string())
}

fn parse_endpoint(input: &str) -> Result<Url, String> {
    Url::parse(input).map_err(|error| format!("invalid updater endpoint {input}: {error}"))
}

pub fn resolve_updater_config(
    plugin: Option<&serde_json::Value>,
    manifest_override: Option<&str>,
    pubkey_override: Option<&str>,
) -> UpdaterConfigResolution {
    let releases_url = match plugin_string(plugin, "releasesUrl") {
        Some(value) => match validated_https_releases_url(value) {
            Ok(url) => Some(url),
            Err(error) => return UpdaterConfigResolution::invalid(error, None),
        },
        None => None,
    };

    if manifest_override.is_some() || pubkey_override.is_some() {
        let (Some(manifests), Some(pubkey)) = (manifest_override, pubkey_override) else {
            return UpdaterConfigResolution::invalid(
                format!("{MANIFEST_URL_ENV} and {PUBKEY_ENV} must be set together"),
                releases_url,
            );
        };
        let pubkey = pubkey.trim();
        if pubkey.is_empty() {
            return UpdaterConfigResolution::invalid(
                format!("{PUBKEY_ENV} must not be empty"),
                releases_url,
            );
        }
        let mut endpoints = Vec::new();
        for value in manifests.split(',').map(str::trim) {
            if value.is_empty() {
                continue;
            }
            let url = match parse_endpoint(value) {
                Ok(url) => url,
                Err(error) => return UpdaterConfigResolution::invalid(error, releases_url),
            };
            if !is_loopback_http_url(&url) {
                return UpdaterConfigResolution::invalid(
                    format!(
                        "{MANIFEST_URL_ENV} only permits loopback HTTP(S) endpoints, got {url}"
                    ),
                    releases_url,
                );
            }
            endpoints.push(url);
        }
        if endpoints.is_empty() {
            return UpdaterConfigResolution::invalid(
                format!("{MANIFEST_URL_ENV} must contain at least one loopback endpoint"),
                releases_url,
            );
        }
        return UpdaterConfigResolution::configured(ResolvedUpdaterConfig {
            endpoints,
            pubkey: pubkey.to_string(),
            releases_url,
            loopback_override: true,
        });
    }

    let endpoint_values = plugin_endpoints(plugin);
    let pubkey = plugin_string(plugin, "pubkey").unwrap_or_default().trim();
    if endpoint_values.is_empty() && pubkey.is_empty() {
        return UpdaterConfigResolution::unconfigured(releases_url);
    }
    if endpoint_values.is_empty() || pubkey.is_empty() {
        return UpdaterConfigResolution::invalid(
            "updater endpoints and pubkey must be configured together".to_string(),
            releases_url,
        );
    }

    let mut endpoints = Vec::new();
    for value in &endpoint_values {
        let url = match parse_endpoint(value) {
            Ok(url) => url,
            Err(error) => return UpdaterConfigResolution::invalid(error, releases_url),
        };
        if url.scheme() != "https" {
            return UpdaterConfigResolution::invalid(
                format!(
                    "updater endpoints must use https outside the loopback test override: {url}"
                ),
                releases_url,
            );
        }
        endpoints.push(url);
    }

    UpdaterConfigResolution::configured(ResolvedUpdaterConfig {
        endpoints,
        pubkey: pubkey.to_string(),
        releases_url,
        loopback_override: false,
    })
}

pub fn resolve_runtime_updater_config(
    config: &tauri::utils::config::Config,
) -> UpdaterConfigResolution {
    resolve_updater_config(
        config.plugins.0.get("updater"),
        env::var(MANIFEST_URL_ENV).ok().as_deref(),
        env::var(PUBKEY_ENV).ok().as_deref(),
    )
}

pub fn apply_loopback_override_to_config(config: &mut tauri::utils::config::Config) {
    let resolution = resolve_runtime_updater_config(config);
    if !resolution
        .configured
        .as_ref()
        .is_some_and(|config| config.loopback_override)
    {
        return;
    }
    let updater_config = config
        .plugins
        .0
        .entry("updater".to_string())
        .or_insert_with(|| serde_json::json!({}));
    if !updater_config.is_object() {
        *updater_config = serde_json::json!({});
    }
    if let Some(object) = updater_config.as_object_mut() {
        object.insert(
            "dangerousInsecureTransportProtocol".to_string(),
            serde_json::Value::from(true),
        );
    }
}

struct UpdaterInner {
    snapshot: DesktopUpdaterSnapshot,
    update: Option<Update>,
}

#[derive(Clone)]
pub struct DesktopUpdaterState {
    config: UpdaterConfigResolution,
    inner: Arc<Mutex<UpdaterInner>>,
}

impl DesktopUpdaterState {
    pub fn new(config: UpdaterConfigResolution, current_version: String) -> Self {
        let invalid_message = config.invalid_message.clone();
        let snapshot = DesktopUpdaterSnapshot {
            runtime: "desktop".to_string(),
            configured: config.configured.is_some(),
            unconfigured_reason: config.unconfigured_reason.clone(),
            current_version,
            phase: if invalid_message.is_some() {
                DesktopUpdaterPhase::Error
            } else {
                DesktopUpdaterPhase::Idle
            },
            checked_at: None,
            update: None,
            progress: None,
            error: invalid_message.map(|message| DesktopUpdaterErrorInfo {
                code: "not_configured".to_string(),
                message,
                retryable: false,
                manual_url: config.releases_url.clone(),
            }),
            releases_url: config.releases_url.clone(),
        };
        Self {
            config,
            inner: Arc::new(Mutex::new(UpdaterInner {
                snapshot,
                update: None,
            })),
        }
    }

    fn snapshot(&self) -> DesktopUpdaterSnapshot {
        self.inner.lock().unwrap().snapshot.clone()
    }
}

fn emit_snapshot<R: tauri::Runtime>(app: &AppHandle<R>, snapshot: &DesktopUpdaterSnapshot) {
    let _ = app.emit(UPDATER_EVENT, snapshot);
}

fn mutate_state<R: tauri::Runtime>(
    app: &AppHandle<R>,
    state: &DesktopUpdaterState,
    mutate: impl FnOnce(&mut UpdaterInner),
) -> DesktopUpdaterSnapshot {
    let snapshot = {
        let mut inner = state.inner.lock().unwrap();
        mutate(&mut inner);
        inner.snapshot.clone()
    };
    emit_snapshot(app, &snapshot);
    snapshot
}

fn phase_in_progress(phase: DesktopUpdaterPhase) -> bool {
    matches!(
        phase,
        DesktopUpdaterPhase::Checking
            | DesktopUpdaterPhase::Downloading
            | DesktopUpdaterPhase::Verifying
            | DesktopUpdaterPhase::Installing
            | DesktopUpdaterPhase::Restarting
    )
}

fn begin_operation<R: tauri::Runtime>(
    app: &AppHandle<R>,
    state: &DesktopUpdaterState,
    phase: DesktopUpdaterPhase,
) -> Result<DesktopUpdaterSnapshot, String> {
    let snapshot = {
        let mut inner = state.inner.lock().unwrap();
        if phase_in_progress(inner.snapshot.phase) {
            return Err(format!(
                "already_in_progress: updater operation already in progress ({})",
                inner.snapshot.phase.as_str()
            ));
        }
        inner.snapshot.phase = phase;
        inner.snapshot.error = None;
        inner.snapshot.progress = None;
        inner.snapshot.clone()
    };
    emit_snapshot(app, &snapshot);
    Ok(snapshot)
}

fn transition_error<R: tauri::Runtime>(
    app: &AppHandle<R>,
    state: &DesktopUpdaterState,
    code: &str,
    message: impl Into<String>,
    retryable: bool,
) -> DesktopUpdaterSnapshot {
    let manual_url = state.config.releases_url.clone();
    mutate_state(app, state, |inner| {
        inner.snapshot.phase = DesktopUpdaterPhase::Error;
        inner.snapshot.progress = None;
        inner.snapshot.error = Some(DesktopUpdaterErrorInfo {
            code: code.to_string(),
            message: message.into(),
            retryable,
            manual_url: manual_url.clone(),
        });
    })
}

fn transition_check_error<R: tauri::Runtime>(
    app: &AppHandle<R>,
    state: &DesktopUpdaterState,
    code: &str,
    message: impl Into<String>,
) -> DesktopUpdaterSnapshot {
    let message = message.into();
    let checked_at = now_rfc3339();
    mutate_state(app, state, |inner| {
        inner.update = None;
        inner.snapshot.phase = DesktopUpdaterPhase::Error;
        inner.snapshot.checked_at = Some(checked_at.clone());
        inner.snapshot.update = None;
        inner.snapshot.progress = None;
        inner.snapshot.error = Some(DesktopUpdaterErrorInfo {
            code: code.to_string(),
            message: message.clone(),
            retryable: error_is_retryable(code),
            manual_url: state.config.releases_url.clone(),
        });
    })
}

fn progress_percent(downloaded: u64, total: Option<u64>) -> Option<u8> {
    let total = total.filter(|total| *total > 0)?;
    Some(((downloaded.saturating_mul(100) / total).min(100)) as u8)
}

fn progress_info(downloaded: u64, total: Option<u64>) -> DesktopUpdaterProgress {
    DesktopUpdaterProgress {
        downloaded_bytes: downloaded,
        total_bytes: total,
        percent: progress_percent(downloaded, total),
    }
}

#[derive(Debug, Default)]
struct ProgressThrottle {
    emitted: bool,
    last_bytes: u64,
    last_percent: u8,
}

impl ProgressThrottle {
    fn should_emit(&mut self, downloaded: u64, total: Option<u64>, completed: bool) -> bool {
        if completed {
            self.emitted = true;
            self.last_bytes = downloaded;
            self.last_percent = progress_percent(downloaded, total).unwrap_or(100);
            return true;
        }
        let percent = progress_percent(downloaded, total).unwrap_or(0);
        let should = !self.emitted
            || downloaded.saturating_sub(self.last_bytes) >= 256 * 1024
            || percent.saturating_sub(self.last_percent) >= 1;
        if should {
            self.emitted = true;
            self.last_bytes = downloaded;
            self.last_percent = percent;
        }
        should
    }
}

fn div_floor(value: i64, divisor: i64) -> i64 {
    let quotient = value / divisor;
    if (value % divisor != 0) && ((value < 0) != (divisor < 0)) {
        quotient - 1
    } else {
        quotient
    }
}

pub fn unix_timestamp_to_rfc3339(timestamp: i64) -> String {
    let mut days = div_floor(timestamp, 86_400);
    let seconds_of_day = timestamp - days * 86_400;
    let hour = seconds_of_day / 3_600;
    let minute = (seconds_of_day % 3_600) / 60;
    let second = seconds_of_day % 60;

    fn leap(year: i64) -> bool {
        (year % 4 == 0 && year % 100 != 0) || year % 400 == 0
    }
    fn days_in_year(year: i64) -> i64 {
        if leap(year) {
            366
        } else {
            365
        }
    }

    let mut year = 1970_i64;
    while days >= days_in_year(year) {
        days -= days_in_year(year);
        year += 1;
    }
    while days < 0 {
        year -= 1;
        days += days_in_year(year);
    }

    let month_lengths = [
        31,
        if leap(year) { 29 } else { 28 },
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ];
    let mut month = 1_i64;
    for length in month_lengths {
        if days < length {
            break;
        }
        days -= length;
        month += 1;
    }
    let day = days + 1;
    format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}Z")
}

pub fn now_rfc3339() -> String {
    let timestamp = match SystemTime::now().duration_since(UNIX_EPOCH) {
        Ok(duration) => duration.as_secs() as i64,
        Err(error) => -(error.duration().as_secs() as i64),
    };
    unix_timestamp_to_rfc3339(timestamp)
}

fn update_info(update: &Update) -> DesktopUpdaterUpdateInfo {
    DesktopUpdaterUpdateInfo {
        version: update.version.clone(),
        current_version: update.current_version.clone(),
        pub_date: update
            .date
            .map(|date| unix_timestamp_to_rfc3339(date.unix_timestamp())),
        notes: update.body.clone(),
        target: update.target.clone(),
    }
}

fn classified_check_error(error: &UpdaterError) -> &'static str {
    match error {
        UpdaterError::EmptyEndpoints | UpdaterError::InsecureTransportProtocol => "not_configured",
        _ => "network_failed",
    }
}

fn classified_download_error(error: &UpdaterError) -> &'static str {
    match error {
        UpdaterError::Minisign(_)
        | UpdaterError::Base64(_)
        | UpdaterError::SignatureUtf8(_)
        | UpdaterError::SignedVersionMismatch { .. }
        | UpdaterError::MissingSignedVersion => "signature_invalid",
        UpdaterError::EmptyEndpoints | UpdaterError::InsecureTransportProtocol => "not_configured",
        _ => "network_failed",
    }
}

fn classified_install_error(error: &UpdaterError) -> &'static str {
    match error {
        UpdaterError::Minisign(_)
        | UpdaterError::Base64(_)
        | UpdaterError::SignatureUtf8(_)
        | UpdaterError::SignedVersionMismatch { .. }
        | UpdaterError::MissingSignedVersion => "signature_invalid",
        UpdaterError::EmptyEndpoints | UpdaterError::InsecureTransportProtocol => "not_configured",
        _ => "install_failed",
    }
}

fn error_is_retryable(code: &str) -> bool {
    matches!(code, "network_failed" | "install_failed")
}

fn validate_download_url(url: &Url, loopback_override: bool) -> Result<(), String> {
    if loopback_override {
        if is_loopback_http_url(url) {
            return Ok(());
        }
        return Err(format!(
            "update download URL must stay on a loopback HTTP(S) host when the loopback test override is active: {url}"
        ));
    }
    if url.scheme() != "https" {
        return Err(format!("update download URL must use https: {url}"));
    }
    Ok(())
}

async fn with_duration_timeout<T>(
    duration: Duration,
    operation: impl Future<Output = T>,
) -> Result<T, String> {
    tokio::time::timeout(duration, operation)
        .await
        .map_err(|_| format!("operation timed out after {} seconds", duration.as_secs()))
}

fn build_updater(
    app: &AppHandle,
    config: &ResolvedUpdaterConfig,
) -> Result<tauri_plugin_updater::Updater, String> {
    app.updater_builder()
        .configure_client(|client| {
            client
                .connect_timeout(CONNECT_TIMEOUT)
                .read_timeout(READ_TIMEOUT)
        })
        .endpoints(config.endpoints.clone())
        .map_err(|error| error.to_string())?
        .pubkey(config.pubkey.clone())
        .build()
        .map_err(|error| error.to_string())
}

fn configured_or_error(state: &DesktopUpdaterState) -> Result<ResolvedUpdaterConfig, String> {
    if let Some(config) = &state.config.configured {
        return Ok(config.clone());
    }
    if let Some(message) = &state.config.invalid_message {
        return Err(format!("not_configured: {message}"));
    }
    Err(format!(
        "not_configured: {}",
        state
            .config
            .unconfigured_reason
            .as_deref()
            .unwrap_or(UNCONFIGURED_REASON)
    ))
}

#[tauri::command]
pub fn desktop_updater_state(app: AppHandle) -> DesktopUpdaterSnapshot {
    app.state::<DesktopUpdaterState>().snapshot()
}

#[tauri::command]
pub async fn desktop_check_update(app: AppHandle) -> Result<DesktopUpdaterSnapshot, String> {
    let state = app.state::<DesktopUpdaterState>().inner().clone();
    let config = configured_or_error(&state)?;
    begin_operation(&app, &state, DesktopUpdaterPhase::Checking)?;

    let updater = match build_updater(&app, &config) {
        Ok(updater) => updater,
        Err(error) => {
            return Ok(transition_error(
                &app,
                &state,
                "not_configured",
                error,
                false,
            ));
        }
    };

    let check_result = match with_duration_timeout(CHECK_TIMEOUT, updater.check()).await {
        Ok(result) => result,
        Err(message) => {
            return Ok(transition_check_error(
                &app,
                &state,
                "network_failed",
                message,
            ));
        }
    };

    match check_result {
        Ok(Some(update)) => {
            if let Err(message) =
                validate_download_url(&update.download_url, config.loopback_override)
            {
                return Ok(transition_check_error(
                    &app,
                    &state,
                    "invalid_download_url",
                    message,
                ));
            }
            let info = update_info(&update);
            let checked_at = now_rfc3339();
            Ok(mutate_state(&app, &state, |inner| {
                inner.update = Some(update);
                inner.snapshot.phase = DesktopUpdaterPhase::Available;
                inner.snapshot.checked_at = Some(checked_at);
                inner.snapshot.update = Some(info);
                inner.snapshot.progress = None;
                inner.snapshot.error = None;
            }))
        }
        Ok(None) => {
            let checked_at = now_rfc3339();
            Ok(mutate_state(&app, &state, |inner| {
                inner.update = None;
                inner.snapshot.phase = DesktopUpdaterPhase::UpToDate;
                inner.snapshot.checked_at = Some(checked_at);
                inner.snapshot.update = None;
                inner.snapshot.progress = None;
                inner.snapshot.error = None;
            }))
        }
        Err(error) => {
            let code = classified_check_error(&error);
            Ok(transition_check_error(
                &app,
                &state,
                code,
                error.to_string(),
            ))
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct InstallPreflightError {
    code: &'static str,
    message: String,
    retryable: bool,
}

impl InstallPreflightError {
    fn new(code: &'static str, message: impl Into<String>, retryable: bool) -> Self {
        Self {
            code,
            message: message.into(),
            retryable,
        }
    }
}

#[cfg(any(target_os = "macos", test))]
#[derive(Debug, Clone, PartialEq, Eq)]
struct MacosInstallTarget {
    bundle: PathBuf,
    relative_executable: PathBuf,
}

#[cfg(any(target_os = "macos", test))]
impl MacosInstallTarget {
    fn executable(&self) -> PathBuf {
        self.bundle.join(&self.relative_executable)
    }
}

#[cfg(any(target_os = "macos", test))]
fn macos_app_bundle_for_executable(executable: &Path) -> Option<PathBuf> {
    executable.ancestors().find_map(|ancestor| {
        if ancestor.extension().is_some_and(|extension| extension == "app") {
            let bundle_relative = executable.strip_prefix(ancestor).ok()?;
            let mut parts = bundle_relative.components();
            if matches!(parts.next(), Some(std::path::Component::Normal(part)) if part == "Contents")
                && matches!(parts.next(), Some(std::path::Component::Normal(part)) if part == "MacOS")
            {
                return Some(ancestor.to_path_buf());
            }
        }
        None
    })
}

#[cfg(any(target_os = "macos", test))]
fn is_macos_volume_path(path: &Path) -> bool {
    path.starts_with("/Volumes")
}

fn probe_writable_dir(directory: &Path) -> std::io::Result<()> {
    let unique = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_nanos())
        .unwrap_or_default();
    let probe = directory.join(format!(
        ".learner-studio-write-probe-{}-{unique}",
        std::process::id()
    ));
    let write_result = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&probe)
        .map(|_| ());
    let remove_result = fs::remove_file(&probe);
    match (write_result, remove_result) {
        (Err(error), _) => Err(error),
        (Ok(()), Err(error)) if error.kind() != std::io::ErrorKind::NotFound => Err(error),
        _ => Ok(()),
    }
}

#[cfg(any(target_os = "macos", test))]
fn macos_install_preflight(executable: &Path) -> Result<MacosInstallTarget, InstallPreflightError> {
    let bundle = macos_app_bundle_for_executable(executable).ok_or_else(|| {
        InstallPreflightError::new(
            "install_failed",
            format!(
                "the running executable is not inside a macOS app bundle: {}",
                executable.display()
            ),
            false,
        )
    })?;
    if is_macos_volume_path(&bundle) {
        return Err(InstallPreflightError::new(
            "running_from_dmg",
            format!(
                "Learner Studio is running from the read-only installer volume at {}. Move it to a writable Applications folder before updating.",
                bundle.display()
            ),
            false,
        ));
    }
    let parent = bundle.parent().ok_or_else(|| {
        InstallPreflightError::new(
            "install_dir_not_writable",
            format!(
                "the app bundle has no parent directory: {}",
                bundle.display()
            ),
            false,
        )
    })?;
    probe_writable_dir(parent).map_err(|error| {
        InstallPreflightError::new(
            "install_dir_not_writable",
            format!(
                "the application install directory {} is not writable: {error}",
                parent.display()
            ),
            true,
        )
    })?;
    let relative_executable = executable
        .strip_prefix(&bundle)
        .expect("the app bundle is an ancestor of the executable")
        .to_path_buf();
    Ok(MacosInstallTarget {
        bundle,
        relative_executable,
    })
}

#[cfg(windows)]
fn windows_install_preflight(executable: &Path) -> Result<PathBuf, InstallPreflightError> {
    let directory = executable.parent().ok_or_else(|| {
        InstallPreflightError::new(
            "install_dir_not_writable",
            format!(
                "the executable has no parent directory: {}",
                executable.display()
            ),
            false,
        )
    })?;
    probe_writable_dir(directory).map_err(|error| {
        InstallPreflightError::new(
            "install_dir_not_writable",
            format!(
                "the application install directory {} is not writable: {error}",
                directory.display()
            ),
            true,
        )
    })?;
    Ok(directory.to_path_buf())
}

#[cfg(target_os = "macos")]
fn preflight_current_install() -> Result<MacosInstallTarget, InstallPreflightError> {
    let executable = std::env::current_exe().map_err(|error| {
        InstallPreflightError::new(
            "install_failed",
            format!("failed to locate the running executable: {error}"),
            false,
        )
    })?;
    macos_install_preflight(&executable)
}

#[cfg(windows)]
fn preflight_current_install() -> Result<PathBuf, InstallPreflightError> {
    let executable = std::env::current_exe().map_err(|error| {
        InstallPreflightError::new(
            "install_failed",
            format!("failed to locate the running executable: {error}"),
            false,
        )
    })?;
    windows_install_preflight(&executable)
}

#[cfg(not(any(target_os = "macos", windows)))]
fn preflight_current_install() -> Result<PathBuf, InstallPreflightError> {
    Err(InstallPreflightError::new(
        "install_failed",
        "in-place desktop updates are supported only on macOS and Windows",
        false,
    ))
}

#[cfg(any(target_os = "macos", test))]
const MACOS_RELAUNCH_SCRIPT: &str = r#"pid="$1"; exe="$2"; i=0; while kill -0 "$pid" 2>/dev/null && [ "$i" -lt 150 ]; do sleep 0.1; i=$((i+1)); done; exec "$exe""#;

#[cfg(any(target_os = "macos", test))]
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RelaunchCommand {
    pub program: OsString,
    pub args: Vec<OsString>,
    pub environment: Vec<(OsString, OsString)>,
}

#[cfg(any(target_os = "macos", test))]
pub fn macos_relaunch_command(
    pid: u32,
    executable: &Path,
    data_home: &Path,
    carry_learner_studio_home: bool,
) -> RelaunchCommand {
    let data_home = data_home.as_os_str().to_os_string();
    let mut environment = vec![(OsString::from("DEEPTUTOR_HOME"), data_home.clone())];
    if carry_learner_studio_home {
        environment.push((OsString::from("LEARNER_STUDIO_HOME"), data_home));
    }
    RelaunchCommand {
        program: OsString::from("/bin/sh"),
        args: vec![
            OsString::from("-c"),
            OsString::from(MACOS_RELAUNCH_SCRIPT),
            OsString::from("_"),
            OsString::from(pid.to_string()),
            executable.as_os_str().to_os_string(),
        ],
        environment,
    }
}

#[cfg(target_os = "macos")]
fn macos_relaunch_process_command(relaunch: &RelaunchCommand) -> Command {
    use std::os::unix::process::CommandExt;

    let mut command = Command::new(&relaunch.program);
    command.args(&relaunch.args);
    for (key, value) in &relaunch.environment {
        command.env(key, value);
    }
    command
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .process_group(0);
    command
}

async fn restart_sidecar_after_failed_install(app: &AppHandle) -> Result<(), String> {
    let restart_app = app.clone();
    tauri::async_runtime::spawn_blocking(move || crate::start_runtime(restart_app))
        .await
        .map_err(|error| format!("failed to join runtime restart task: {error}"))?
}

fn begin_install_operation<R: tauri::Runtime>(
    app: &AppHandle<R>,
    state: &DesktopUpdaterState,
) -> Result<Update, String> {
    let result = {
        let mut inner = state.inner.lock().unwrap();
        if phase_in_progress(inner.snapshot.phase) {
            Err(format!(
                "already_in_progress: updater operation already in progress ({})",
                inner.snapshot.phase.as_str()
            ))
        } else if let Some(update) = inner.update.clone() {
            inner.snapshot.phase = DesktopUpdaterPhase::Downloading;
            inner.snapshot.error = None;
            inner.snapshot.progress = None;
            Ok((update, inner.snapshot.clone()))
        } else {
            Err("no_update_available: no checked update is available for installation".to_string())
        }
    };
    let (update, snapshot) = result?;
    emit_snapshot(app, &snapshot);
    Ok(update)
}

#[tauri::command]
pub async fn desktop_install_update(app: AppHandle) -> Result<DesktopUpdaterSnapshot, String> {
    let state = app.state::<DesktopUpdaterState>().inner().clone();
    let config = configured_or_error(&state)?;
    let update = begin_install_operation(&app, &state)?;

    if let Err(message) = validate_download_url(&update.download_url, config.loopback_override) {
        return Ok(transition_error(
            &app,
            &state,
            "invalid_download_url",
            message,
            false,
        ));
    }

    let install_target = match preflight_current_install() {
        Ok(target) => target,
        Err(error) => {
            return Ok(transition_error(
                &app,
                &state,
                error.code,
                error.message,
                error.retryable,
            ));
        }
    };
    #[cfg(not(target_os = "macos"))]
    let _ = &install_target;

    let progress_state = state.clone();
    let progress_app = app.clone();
    let mut downloaded = 0_u64;
    let mut throttle = ProgressThrottle::default();
    let finish_state = state.clone();
    let finish_app = app.clone();
    let download_result = update
        .download(
            move |chunk_len, content_length| {
                downloaded = downloaded.saturating_add(chunk_len as u64);
                if throttle.should_emit(downloaded, content_length, false) {
                    let progress = progress_info(downloaded, content_length);
                    mutate_state(&progress_app, &progress_state, |inner| {
                        inner.snapshot.phase = DesktopUpdaterPhase::Downloading;
                        inner.snapshot.progress = Some(progress);
                        inner.snapshot.error = None;
                    });
                }
            },
            move || {
                mutate_state(&finish_app, &finish_state, |inner| {
                    inner.snapshot.phase = DesktopUpdaterPhase::Verifying;
                    if let Some(progress) = &mut inner.snapshot.progress {
                        progress.percent = Some(100);
                    }
                });
            },
        )
        .await;

    let bytes = match download_result {
        Ok(bytes) => bytes,
        Err(error) => {
            let code = classified_download_error(&error);
            return Ok(transition_error(
                &app,
                &state,
                code,
                error.to_string(),
                error_is_retryable(code),
            ));
        }
    };

    #[cfg(target_os = "macos")]
    let resolved_home = crate::sidecar::data_home();
    #[cfg(target_os = "macos")]
    let carry_learner_studio_home = env::var_os("LEARNER_STUDIO_HOME").is_some();

    mutate_state(&app, &state, |inner| {
        inner.snapshot.phase = DesktopUpdaterPhase::Installing;
        inner.snapshot.progress = None;
        inner.snapshot.error = None;
    });

    let stop_app = app.clone();
    if let Err(error) = tauri::async_runtime::spawn_blocking(move || {
        crate::stop_current_sidecar(&stop_app);
    })
    .await
    {
        let message = format!("failed to stop the Learner Studio runtime before install: {error}");
        let _ = restart_sidecar_after_failed_install(&app).await;
        return Ok(transition_error(
            &app,
            &state,
            "install_failed",
            message,
            true,
        ));
    }

    let install_update = update.clone();
    let install_result =
        tauri::async_runtime::spawn_blocking(move || install_update.install(&bytes)).await;

    match install_result {
        Err(error) => {
            let restart = restart_sidecar_after_failed_install(&app).await;
            let mut message = format!("failed to join the update installer task: {error}");
            if let Err(restart_error) = restart {
                message.push_str(&format!(
                    "; restarting the runtime also failed: {restart_error}"
                ));
            }
            Ok(transition_error(
                &app,
                &state,
                "install_failed",
                message,
                true,
            ))
        }
        Ok(Err(error)) => {
            let code = classified_install_error(&error);
            let restart = restart_sidecar_after_failed_install(&app).await;
            let mut message = error.to_string();
            if let Err(restart_error) = restart {
                message.push_str(&format!(
                    "; restarting the runtime also failed: {restart_error}"
                ));
            }
            Ok(transition_error(
                &app,
                &state,
                code,
                message,
                error_is_retryable(code),
            ))
        }
        Ok(Ok(())) => {
            #[cfg(target_os = "macos")]
            {
                mutate_state(&app, &state, |inner| {
                    inner.snapshot.phase = DesktopUpdaterPhase::Restarting;
                    inner.snapshot.error = None;
                });
                let relaunch_executable = install_target.executable();
                let relaunch = macos_relaunch_command(
                    std::process::id(),
                    &relaunch_executable,
                    &resolved_home,
                    carry_learner_studio_home,
                );
                match macos_relaunch_process_command(&relaunch).spawn() {
                    Ok(_) => {
                        app.exit(0);
                        Ok(state.snapshot())
                    }
                    Err(error) => {
                        let restart = restart_sidecar_after_failed_install(&app).await;
                        let mut message = format!(
                            "the update was installed but restarting Learner Studio failed: {error}"
                        );
                        if let Err(restart_error) = restart {
                            message.push_str(&format!(
                                "; restarting the runtime also failed: {restart_error}"
                            ));
                        }
                        Ok(transition_error(
                            &app,
                            &state,
                            "install_failed",
                            message,
                            false,
                        ))
                    }
                }
            }
            #[cfg(windows)]
            {
                mutate_state(&app, &state, |inner| {
                    inner.snapshot.phase = DesktopUpdaterPhase::Restarting;
                    inner.snapshot.error = None;
                });
                app.exit(0);
                Ok(state.snapshot())
            }
            #[cfg(not(any(target_os = "macos", windows)))]
            {
                Ok(transition_error(
                    &app,
                    &state,
                    "install_failed",
                    "in-place desktop updates are supported only on macOS and Windows",
                    false,
                ))
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn plugin_config(endpoints: Vec<&str>, pubkey: &str) -> serde_json::Value {
        json!({
            "endpoints": endpoints,
            "pubkey": pubkey,
        })
    }

    const TEST_UPDATE_PUBLIC_KEY: &str = "test-update-public-key";
    const TEST_UPDATE_SIGNATURE: &str = "test-update-signature";

    fn test_app_and_update() -> (tauri::App<tauri::test::MockRuntime>, Update) {
        let mut context = tauri::test::mock_context(tauri::test::noop_assets());
        context.config_mut().plugins.0.insert(
            "updater".to_string(),
            json!({
                "pubkey": TEST_UPDATE_PUBLIC_KEY,
                "endpoints": ["https://example.invalid/update"],
            }),
        );
        let app = tauri::test::mock_builder()
            .plugin(
                tauri_plugin_updater::Builder::new()
                    .target("test-target")
                    .pubkey(TEST_UPDATE_PUBLIC_KEY)
                    .build(),
            )
            .build(context)
            .unwrap();
        let updater = app
            .handle()
            .updater_builder()
            .endpoints(vec!["https://example.invalid/update".parse().unwrap()])
            .unwrap()
            .build()
            .unwrap();
        let update = updater
            .restore_update(json!({
                "version": "2.0.0",
                "notes": "Cached release notes",
                "pub_date": "2025-01-01T00:00:00Z",
                "platforms": {
                    "test-target": {
                        "url": "https://example.invalid/package",
                        "signature": TEST_UPDATE_SIGNATURE,
                    }
                }
            }))
            .unwrap()
            .unwrap();
        (app, update)
    }

    fn configured_state() -> DesktopUpdaterState {
        DesktopUpdaterState::new(
            UpdaterConfigResolution::configured(ResolvedUpdaterConfig {
                endpoints: vec!["https://example.invalid/latest.json".parse().unwrap()],
                pubkey: TEST_UPDATE_PUBLIC_KEY.to_string(),
                releases_url: None,
                loopback_override: false,
            }),
            "1.0.0".to_string(),
        )
    }

    #[test]
    fn default_empty_plugin_config_is_unconfigured_and_offline() {
        let plugin = plugin_config(vec![], "");
        let resolution = resolve_updater_config(Some(&plugin), None, None);

        assert!(resolution.configured.is_none());
        assert_eq!(
            resolution.unconfigured_reason.as_deref(),
            Some(UNCONFIGURED_REASON)
        );
        assert!(resolution.invalid_message.is_none());
    }

    #[test]
    fn production_endpoints_must_be_https() {
        let plugin = plugin_config(vec!["http://example.com/latest.json"], "public");
        let resolution = resolve_updater_config(Some(&plugin), None, None);

        assert!(resolution.configured.is_none());
        assert!(resolution
            .invalid_message
            .unwrap()
            .contains("must use https"));
    }

    #[test]
    fn production_config_accepts_multiple_https_endpoints_and_releases_url() {
        let plugin = json!({
            "endpoints": ["https://github.com/a/b/releases/latest/download/latest.json", "https://mirror.example.com/latest.json"],
            "pubkey": "public",
            "releasesUrl": "https://github.com/a/b/releases",
        });
        let resolution = resolve_updater_config(Some(&plugin), None, None);
        let config = resolution.configured.unwrap();

        assert_eq!(config.endpoints.len(), 2);
        assert!(!config.loopback_override);
        assert_eq!(
            config.releases_url.as_deref(),
            Some("https://github.com/a/b/releases")
        );
    }

    #[test]
    fn loopback_override_accepts_only_loopback_endpoints() {
        let resolution = resolve_updater_config(
            None,
            Some("http://127.0.0.1:8787/latest.json,http://localhost:8788/latest.json,http://[::1]:8789/latest.json"),
            Some("public"),
        );
        let config = resolution.configured.unwrap();

        assert!(config.loopback_override);
        assert_eq!(config.endpoints.len(), 3);
    }

    #[test]
    fn loopback_override_rejects_remote_or_non_loopback_http() {
        for endpoint in [
            "http://example.com/latest.json",
            "https://example.com/latest.json",
            "http://192.168.1.10/latest.json",
        ] {
            let resolution = resolve_updater_config(None, Some(endpoint), Some("public"));
            assert!(
                resolution.configured.is_none(),
                "endpoint unexpectedly accepted: {endpoint}"
            );
            assert!(resolution
                .invalid_message
                .unwrap()
                .contains("only permits loopback"));
        }
    }

    #[test]
    fn loopback_override_requires_manifest_and_pubkey_together() {
        let missing_key = resolve_updater_config(None, Some("http://127.0.0.1/latest.json"), None);
        let missing_url = resolve_updater_config(None, None, Some("public"));

        assert!(missing_key.invalid_message.unwrap().contains("together"));
        assert!(missing_url.invalid_message.unwrap().contains("together"));
    }

    #[test]
    fn releases_url_must_be_external_https() {
        for value in [
            "http://127.0.0.1/releases",
            "http://example.com/releases",
            "file:///tmp/releases",
        ] {
            let plugin = json!({
                "endpoints": ["https://example.com/latest.json"],
                "pubkey": "public",
                "releasesUrl": value,
            });
            let resolution = resolve_updater_config(Some(&plugin), None, None);
            assert!(resolution.configured.is_none(), "{value} accepted");
        }
    }

    #[test]
    fn download_url_validation_enforces_https_in_production() {
        let https = Url::parse("https://github.com/example/release/package.tar.gz").unwrap();
        assert!(validate_download_url(&https, false).is_ok());

        for value in [
            "http://github.com/example/release/package.tar.gz",
            "http://127.0.0.1:8787/package.tar.gz",
            "file:///tmp/package.tar.gz",
        ] {
            let url = Url::parse(value).unwrap();
            let error = validate_download_url(&url, false).unwrap_err();
            assert!(error.contains("must use https"), "{error}");
        }
    }

    #[test]
    fn download_url_validation_keeps_loopback_override_local() {
        for value in [
            "http://127.0.0.1:8787/package.tar.gz",
            "http://localhost:8787/package.tar.gz",
            "http://[::1]:8787/package.tar.gz",
            "https://127.0.0.1:8787/package.tar.gz",
        ] {
            let url = Url::parse(value).unwrap();
            assert!(validate_download_url(&url, true).is_ok(), "{value}");
        }

        for value in [
            "https://github.com/example/release/package.tar.gz",
            "http://192.168.1.10:8787/package.tar.gz",
            "file:///tmp/package.tar.gz",
        ] {
            let url = Url::parse(value).unwrap();
            let error = validate_download_url(&url, true).unwrap_err();
            assert!(error.contains("loopback"), "{error}");
        }
    }

    #[test]
    fn check_timeout_helper_preserves_success_and_bounds_stalled_checks() {
        tauri::async_runtime::block_on(async {
            assert_eq!(
                with_duration_timeout(Duration::from_millis(20), async { 7 })
                    .await
                    .unwrap(),
                7
            );
            let error =
                with_duration_timeout(Duration::from_millis(5), std::future::pending::<()>())
                    .await
                    .unwrap_err();
            assert!(error.contains("timed out"), "{error}");
        });
    }

    #[test]
    fn install_operation_start_is_atomic_for_concurrent_callers_and_preserves_update_on_error() {
        let (app, update) = test_app_and_update();
        let handle = app.handle().clone();
        let state = configured_state();
        {
            let mut inner = state.inner.lock().unwrap();
            inner.update = Some(update);
            inner.snapshot.phase = DesktopUpdaterPhase::Available;
        }

        let results = std::thread::scope(|scope| {
            let first = scope.spawn(|| begin_install_operation(&handle, &state));
            let second = scope.spawn(|| begin_install_operation(&handle, &state));
            (
                first.join().expect("first install thread panicked"),
                second.join().expect("second install thread panicked"),
            )
        });

        let successes = [&results.0, &results.1]
            .into_iter()
            .filter(|result| result.is_ok())
            .count();
        let conflicts = [&results.0, &results.1]
            .into_iter()
            .filter(|result| {
                result
                    .as_ref()
                    .err()
                    .is_some_and(|error| error.starts_with("already_in_progress:"))
            })
            .count();
        assert_eq!(successes, 1, "exactly one caller may claim the install");
        assert_eq!(conflicts, 1, "the other caller must see the claimed state");
        assert_eq!(state.snapshot().phase, DesktopUpdaterPhase::Downloading);

        transition_error(
            &handle,
            &state,
            "install_dir_not_writable",
            "read-only install directory",
            false,
        );
        let inner = state.inner.lock().unwrap();
        assert_eq!(inner.snapshot.phase, DesktopUpdaterPhase::Error);
        assert!(
            inner.update.is_some(),
            "a failed preflight must keep the downloaded update handle for retry"
        );
    }

    #[test]
    fn install_operation_start_requires_a_checked_update_without_changing_phase() {
        let (app, _update) = test_app_and_update();
        let handle = app.handle().clone();
        let state = configured_state();
        state.inner.lock().unwrap().snapshot.phase = DesktopUpdaterPhase::Available;

        let error = match begin_install_operation(&handle, &state) {
            Ok(_) => panic!("install unexpectedly started without a checked update"),
            Err(error) => error,
        };

        assert!(error.starts_with("no_update_available:"), "{error}");
        assert_eq!(state.snapshot().phase, DesktopUpdaterPhase::Available);
    }

    #[test]
    fn rfc3339_conversion_matches_known_utc_dates() {
        assert_eq!(unix_timestamp_to_rfc3339(0), "1970-01-01T00:00:00Z");
        assert_eq!(
            unix_timestamp_to_rfc3339(1_704_067_200),
            "2024-01-01T00:00:00Z"
        );
        assert_eq!(
            unix_timestamp_to_rfc3339(1_582_934_400),
            "2020-02-29T00:00:00Z"
        );
        assert_eq!(unix_timestamp_to_rfc3339(-1), "1969-12-31T23:59:59Z");
    }

    #[test]
    fn progress_throttle_emits_first_percent_or_large_chunk_and_completion() {
        let mut throttle = ProgressThrottle::default();
        assert!(throttle.should_emit(1, Some(1_000_000), false));
        assert!(!throttle.should_emit(2_000, Some(1_000_000), false));
        assert!(throttle.should_emit(20_000, Some(1_000_000), false));

        let mut byte_throttle = ProgressThrottle::default();
        assert!(byte_throttle.should_emit(1, None, false));
        assert!(!byte_throttle.should_emit(200_000, None, false));
        assert!(byte_throttle.should_emit(300_000, None, false));
        assert!(byte_throttle.should_emit(300_000, None, true));
    }

    #[test]
    fn progress_percent_is_floored_and_clamped() {
        assert_eq!(progress_percent(0, Some(100)), Some(0));
        assert_eq!(progress_percent(999, Some(1000)), Some(99));
        assert_eq!(progress_percent(1200, Some(1000)), Some(100));
        assert_eq!(progress_percent(10, None), None);
        assert_eq!(progress_percent(10, Some(0)), None);
    }

    #[test]
    fn macos_bundle_path_requires_contents_macos_inside_app() {
        assert_eq!(
            macos_app_bundle_for_executable(Path::new(
                "/Users/me/Applications/Learner Studio.app/Contents/MacOS/learner-studio"
            )),
            Some(PathBuf::from("/Users/me/Applications/Learner Studio.app"))
        );
        assert_eq!(
            macos_app_bundle_for_executable(Path::new(
                "/Volumes/Learner Studio/Learner Studio.app/Contents/MacOS/learner-studio"
            )),
            Some(PathBuf::from("/Volumes/Learner Studio/Learner Studio.app"))
        );
        assert!(macos_app_bundle_for_executable(Path::new(
            "/tmp/Learner Studio.app/Contents/Resources/learner-studio"
        ))
        .is_none());
        assert!(macos_app_bundle_for_executable(Path::new(
            "/tmp/not-an-app/Contents/MacOS/learner-studio"
        ))
        .is_none());
    }

    #[test]
    fn macos_dmg_path_is_classified_before_writing() {
        let error = macos_install_preflight(Path::new(
            "/Volumes/Learner Studio/Learner Studio.app/Contents/MacOS/learner-studio",
        ))
        .unwrap_err();

        assert_eq!(error.code, "running_from_dmg");
        assert!(!error.retryable);
    }

    #[cfg(unix)]
    #[test]
    fn macos_unwritable_parent_is_rejected() {
        use std::os::unix::fs::PermissionsExt;

        let root = env::temp_dir().join(format!(
            "learner-studio-updater-test-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let parent = root.join("Applications");
        let bundle = parent.join("Learner Studio.app");
        fs::create_dir_all(&bundle).unwrap();
        fs::set_permissions(&parent, fs::Permissions::from_mode(0o555)).unwrap();
        let executable = bundle.join("Contents/MacOS/learner-studio");

        let error = macos_install_preflight(&executable).unwrap_err();

        fs::set_permissions(&parent, fs::Permissions::from_mode(0o755)).unwrap();
        fs::remove_dir_all(&root).unwrap();
        assert_eq!(error.code, "install_dir_not_writable");
        assert!(error.retryable);
    }

    #[test]
    fn macos_preflight_resolves_bundle_and_relative_executable() {
        let root = env::temp_dir().join(format!(
            "learner-studio-preflight-test-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let parent = root.join("Applications");
        let bundle = parent.join("Learner Studio.app");
        let executable = bundle.join("Contents/MacOS/learner-studio");
        fs::create_dir_all(executable.parent().unwrap()).unwrap();

        let target = macos_install_preflight(&executable).unwrap();

        assert_eq!(target.bundle, bundle);
        assert_eq!(
            target.relative_executable,
            PathBuf::from("Contents")
                .join("MacOS")
                .join("learner-studio")
        );
        assert_eq!(target.executable(), executable);
        fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn macos_relaunch_command_waits_for_pid_then_execs_original_executable() {
        use std::ffi::OsStr;

        let executable =
            Path::new("/Users/me/Applications/Learner Studio.app/Contents/MacOS/learner-studio");
        let data_home = Path::new("/Users/me/Isolated Learner Home");
        let command = macos_relaunch_command(4321, executable, data_home, true);

        assert_eq!(command.program, OsStr::new("/bin/sh"));
        assert_eq!(command.args[0], OsStr::new("-c"));
        assert_eq!(command.args[1], OsStr::new(MACOS_RELAUNCH_SCRIPT));
        assert_eq!(command.args[2], OsStr::new("_"));
        assert_eq!(command.args[3], OsStr::new("4321"));
        assert_eq!(command.args[4], executable.as_os_str());
        let script = command.args[1].to_string_lossy();
        assert!(script.contains("kill -0 \"$pid\""));
        assert!(script.contains("[ \"$i\" -lt 150 ]"));
        assert!(script.contains("exec \"$exe\""));
        assert!(!script.contains("/usr/bin/open"));
        assert!(command.environment.iter().any(|(key, value)| {
            key == OsStr::new("DEEPTUTOR_HOME") && value == data_home.as_os_str()
        }));
        assert!(command.environment.iter().any(|(key, value)| {
            key == OsStr::new("LEARNER_STUDIO_HOME") && value == data_home.as_os_str()
        }));
    }

    #[test]
    fn macos_relaunch_command_only_carries_learner_home_when_it_was_set() {
        use std::ffi::OsStr;

        let executable = Path::new("/tmp/Learner Studio.app/Contents/MacOS/learner-studio");
        let data_home = Path::new("/tmp/learner-home");
        let without_learner_home = macos_relaunch_command(1, executable, data_home, false);
        let with_learner_home = macos_relaunch_command(1, executable, data_home, true);

        assert!(!without_learner_home
            .environment
            .iter()
            .any(|(key, _)| key == OsStr::new("LEARNER_STUDIO_HOME")));
        assert!(without_learner_home.environment.iter().any(|(key, value)| {
            key == OsStr::new("DEEPTUTOR_HOME") && value == data_home.as_os_str()
        }));
        assert!(with_learner_home.environment.iter().any(|(key, value)| {
            key == OsStr::new("LEARNER_STUDIO_HOME") && value == data_home.as_os_str()
        }));
    }

    #[cfg(target_os = "macos")]
    struct MacosTestDirectory(PathBuf);

    #[cfg(target_os = "macos")]
    impl MacosTestDirectory {
        fn new(name: &str) -> Self {
            let path = env::temp_dir().join(format!(
                "learner-studio-{name}-{}-{}",
                std::process::id(),
                SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .unwrap()
                    .as_nanos()
            ));
            fs::create_dir_all(&path).unwrap();
            Self(path)
        }
    }

    #[cfg(target_os = "macos")]
    impl Drop for MacosTestDirectory {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_relaunch_probe_execs_after_old_pid_and_preserves_environment() {
        use std::ffi::OsStr;
        use std::os::unix::fs::PermissionsExt;

        let root = MacosTestDirectory::new("relaunch-probe");
        let bundle = root.0.join("Learner Studio.app");
        let executable = bundle.join("Contents/MacOS/learner-studio");
        fs::create_dir_all(executable.parent().unwrap()).unwrap();
        let output = root.0.join("probe-output.txt");
        let release = root.0.join("release-old-process");
        let probe_script = r#"#!/bin/sh
if kill -0 "$PROBE_OLD_PID" 2>/dev/null; then
  old_alive=yes
else
  old_alive=no
fi
{
  printf 'deeptutor=%s\n' "${DEEPTUTOR_HOME-}"
  printf 'learner=%s\n' "${LEARNER_STUDIO_HOME-}"
  printf 'home=%s\n' "${HOME-}"
  printf 'old_alive=%s\n' "$old_alive"
} > "$PROBE_OUTPUT"
"#;
        fs::write(&executable, probe_script).unwrap();
        fs::set_permissions(&executable, fs::Permissions::from_mode(0o755)).unwrap();

        let mut old_process = Command::new("/bin/sh")
            .arg("-c")
            .arg("while [ ! -e \"$PROBE_RELEASE\" ]; do sleep 0.05; done")
            .env("PROBE_RELEASE", &release)
            .spawn()
            .unwrap();
        let old_pid = old_process.id();
        let old_wait = std::thread::spawn(move || old_process.wait());

        let data_home = root.0.join("isolated data home");
        let user_home = root.0.join("user home");
        fs::create_dir_all(&data_home).unwrap();
        fs::create_dir_all(&user_home).unwrap();
        let relaunch = macos_relaunch_command(old_pid, &executable, &data_home, true);
        let mut command = macos_relaunch_process_command(&relaunch);
        command
            .env("PROBE_OUTPUT", &output)
            .env("PROBE_OLD_PID", old_pid.to_string())
            .env("HOME", &user_home);
        assert!(command.get_envs().any(|(key, value)| {
            key == OsStr::new("DEEPTUTOR_HOME") && value == Some(data_home.as_os_str())
        }));
        let mut helper = command.spawn().unwrap();

        std::thread::sleep(Duration::from_millis(200));
        fs::write(&release, b"release").unwrap();
        let deadline = std::time::Instant::now() + Duration::from_secs(5);
        while !output.is_file() && std::time::Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(50));
        }

        assert!(output.is_file(), "relaunch probe did not write its output");
        assert!(helper.wait().unwrap().success());
        assert!(old_wait.join().unwrap().unwrap().success());
        let output = fs::read_to_string(output).unwrap();
        assert!(output.contains(&format!("deeptutor={}\n", data_home.display())));
        assert!(output.contains(&format!("learner={}\n", data_home.display())));
        assert!(output.contains(&format!("home={}\n", user_home.display())));
        assert!(output.contains("old_alive=no\n"), "{output}");
    }

    #[test]
    fn error_classification_distinguishes_signature_network_and_install() {
        assert_eq!(
            classified_download_error(&UpdaterError::MissingSignedVersion),
            "signature_invalid"
        );
        assert_eq!(
            classified_check_error(&UpdaterError::ReleaseNotFound),
            "network_failed"
        );
        assert_eq!(
            classified_install_error(&UpdaterError::InvalidUpdaterFormat),
            "install_failed"
        );
        assert_eq!(
            classified_check_error(&UpdaterError::InsecureTransportProtocol),
            "not_configured"
        );
    }

    #[test]
    fn in_progress_phases_block_operations_but_final_states_do_not() {
        for phase in [
            DesktopUpdaterPhase::Checking,
            DesktopUpdaterPhase::Downloading,
            DesktopUpdaterPhase::Verifying,
            DesktopUpdaterPhase::Installing,
            DesktopUpdaterPhase::Restarting,
        ] {
            assert!(phase_in_progress(phase));
        }
        for phase in [
            DesktopUpdaterPhase::Idle,
            DesktopUpdaterPhase::UpToDate,
            DesktopUpdaterPhase::Available,
            DesktopUpdaterPhase::Error,
        ] {
            assert!(!phase_in_progress(phase));
        }
    }

    #[test]
    fn snapshot_json_contract_uses_stable_snake_case_fields() {
        let snapshot = DesktopUpdaterSnapshot {
            runtime: "desktop".to_string(),
            configured: true,
            unconfigured_reason: None,
            current_version: "0.9.0-beta.1".to_string(),
            phase: DesktopUpdaterPhase::Available,
            checked_at: Some("2026-12-07T06:00:00Z".to_string()),
            update: Some(DesktopUpdaterUpdateInfo {
                version: "0.9.0-beta.2".to_string(),
                current_version: "0.9.0-beta.1".to_string(),
                pub_date: Some("2026-12-07T06:00:00Z".to_string()),
                notes: Some("notes".to_string()),
                target: "darwin-aarch64".to_string(),
            }),
            progress: Some(DesktopUpdaterProgress {
                downloaded_bytes: 1_048_576,
                total_bytes: Some(52_428_800),
                percent: Some(2),
            }),
            error: None,
            releases_url: Some("https://github.com/example/releases".to_string()),
        };
        let value = serde_json::to_value(&snapshot).unwrap();

        assert_eq!(value["runtime"], "desktop");
        assert_eq!(value["phase"], "available");
        assert_eq!(value["current_version"], "0.9.0-beta.1");
        assert_eq!(value["update"]["pub_date"], "2026-12-07T06:00:00Z");
        assert_eq!(value["progress"]["downloaded_bytes"], 1_048_576);
        assert!(value.get("error").is_some());
        assert!(value["error"].is_null());
    }
}
