use std::fs;
use std::path::{Path, PathBuf};
use std::process::Child;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use crate::handshake::{http_get_success, validate_payload, ReadyPayload, ValidatedReady};
use crate::logging::{append_log, drain_child_output, ensure_log_dir};
use crate::process::{spawn_sidecar as spawn_process, terminate_child_tree, JobHandle};
use crate::runtime::{
    is_packaged_runtime, resolve_runtime, spawn_plan, RuntimeOverrides, RuntimeResolution,
};

pub struct Sidecar {
    pub child: Child,
    pub ready_path: PathBuf,
    pub log_path: PathBuf,
    job: Option<JobHandle>,
}

pub type SharedSidecar = Arc<Mutex<Sidecar>>;

fn candidate_resource_dir() -> Option<PathBuf> {
    let executable = std::env::current_exe().ok()?;
    for ancestor in executable.ancestors() {
        if is_packaged_runtime(&ancestor.join("runtime")) {
            return Some(ancestor.to_path_buf());
        }
        let resources = ancestor.join("Resources");
        if is_packaged_runtime(&resources.join("runtime")) {
            return Some(resources);
        }
        let resources = ancestor.join("resources");
        if is_packaged_runtime(&resources.join("runtime")) {
            return Some(resources);
        }
    }
    None
}

fn resolution() -> Result<RuntimeResolution, String> {
    resolve_runtime(
        candidate_resource_dir().as_deref(),
        &RuntimeOverrides::from_env(),
    )
}

pub fn data_home() -> PathBuf {
    resolution()
        .map(|runtime| runtime.home)
        .unwrap_or_else(|_| crate::runtime::installed_home())
}

pub fn spawn_sidecar() -> Result<Sidecar, String> {
    spawn_sidecar_with_resources(candidate_resource_dir().as_deref())
}

pub fn spawn_sidecar_with_resources(resource_dir: Option<&Path>) -> Result<Sidecar, String> {
    let runtime = resolve_runtime(resource_dir, &RuntimeOverrides::from_env())?;
    let log_dir =
        ensure_log_dir(&runtime.home).map_err(|error| format!("create log directory: {error}"))?;
    let log_path = log_dir.join("desktop-shell.log");
    append_log(
        &log_path,
        &format!(
            "starting desktop sidecar: source={:?}, repository={}, python={}, home={}",
            runtime.source,
            runtime.repository.display(),
            runtime.python.display(),
            runtime.home.display()
        ),
    );

    let ready_path = std::env::temp_dir().join(format!(
        "learner-studio-ready-{}-{}.json",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|duration| duration.as_nanos())
            .unwrap_or_default()
    ));
    let _ = fs::remove_file(&ready_path);
    let plan = spawn_plan(&runtime, &ready_path);
    let mut spawned =
        spawn_process(&plan).map_err(|error| format!("start Learner Studio runtime: {error}"))?;
    drain_child_output(&mut spawned.child, &log_dir);
    append_log(
        &log_path,
        &format!(
            "sidecar process started; ready file {}",
            ready_path.display()
        ),
    );
    Ok(Sidecar {
        child: spawned.child,
        ready_path,
        log_path,
        job: spawned.job,
    })
}

pub fn read_ready(path: &Path) -> Result<Option<ValidatedReady>, String> {
    if !path.exists() {
        return Ok(None);
    }
    let bytes = fs::read(path).map_err(|error| format!("read ready file: {error}"))?;
    if bytes.is_empty() {
        return Ok(None);
    }
    let payload: ReadyPayload =
        serde_json::from_slice(&bytes).map_err(|error| format!("parse ready file: {error}"))?;
    Ok(Some(validate_payload(&payload)?))
}

pub fn health_ok(backend_url: &str) -> bool {
    let Ok(url) = crate::urls::health_url(backend_url) else {
        return false;
    };
    http_get_success(&url, Duration::from_millis(1200)).is_ok()
}

pub fn sidecar_exited(sidecar: &SharedSidecar) -> bool {
    match sidecar.lock() {
        Ok(mut guard) => crate::process::child_exited(&mut guard.child).unwrap_or(true),
        Err(_) => true,
    }
}

pub fn wait_ready(
    path: &Path,
    backend: impl Fn(&str) -> bool,
    exited: impl Fn() -> bool,
    timeout: Duration,
) -> Result<ValidatedReady, String> {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if exited() {
            let _ = fs::remove_file(path);
            return Err("Learner Studio runtime exited before becoming ready".into());
        }
        let ready = match read_ready(path) {
            Ok(ready) => ready,
            Err(error) => {
                let _ = fs::remove_file(path);
                return Err(error);
            }
        };
        if let Some(payload) = ready {
            if backend(payload.backend_url.as_str())
                && http_get_success(&payload.studio_url, Duration::from_millis(1200)).is_ok()
            {
                // The file contains a one-time sign-in credential. It is consumed
                // here and must not remain in a shared temporary directory.
                let _ = fs::remove_file(path);
                return Ok(payload);
            }
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    let _ = exited();
    let _ = fs::remove_file(path);
    Err("Learner Studio runtime did not become ready in time".into())
}

pub fn stop_sidecar(sidecar: SharedSidecar) {
    let Ok(mut sidecar) = sidecar.lock() else {
        return;
    };
    let job = sidecar.job.take();
    terminate_child_tree(&mut sidecar.child, job.as_ref());
    append_log(&sidecar.log_path, "sidecar stopped");
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader, Write};
    use std::net::{TcpListener, TcpStream};

    #[test]
    fn ready_requires_a_studio_page_after_backend_health() {
        let path = std::env::temp_dir().join(format!("studio-test-{}.json", std::process::id()));
        for (kind, body, valid) in [
            ("application/json", r#"{"status":"ok"}"#, false),
            ("text/html", "<html>Unavailable</html>", false),
            (
                "text/html; charset=utf-8",
                r#"<script src="/_next/static/app.js"></script>"#,
                true,
            ),
        ] {
            let listener = TcpListener::bind("127.0.0.1:0").unwrap();
            let addr = listener.local_addr().unwrap();
            let payload = serde_json::json!({
                "url": format!("http://{addr}"),
                "bootstrap_url": format!("http://{addr}/api/auth/local-bootstrap?token=test"),
                "backend_url": "http://127.0.0.1:8001",
                "frontend_port": addr.port(),
                "backend_port": 8001,
                "launcher_pid": 123
            });
            fs::write(&path, payload.to_string()).unwrap();
            let server = std::thread::spawn(move || {
                let (stream, _) = listener.accept().unwrap();
                let request: Vec<_> = BufReader::new(&stream)
                    .lines()
                    .map_while(Result::ok)
                    .take_while(|line| !line.is_empty())
                    .collect();
                if !request.is_empty() {
                    write!(
                        &stream,
                        "HTTP/1.1 200 OK\r\nContent-Type: {kind}\r\n\r\n{body}"
                    )
                    .unwrap();
                }
                request
            });
            let ready = wait_ready(&path, |_| true, || false, Duration::from_millis(300));
            // Unblock accept even if a regression skipped the frontend probe.
            drop(TcpStream::connect(addr));
            let request = server.join().unwrap();
            assert_eq!(ready.is_ok(), valid, "{body}");
            assert!(request[0].starts_with("GET /studio HTTP/"));
            assert!(request.contains(&format!("Host: {addr}")));
            assert!(!path.exists());
        }
    }

    #[test]
    fn missing_ready_file_is_none() {
        assert!(read_ready(Path::new("/definitely/missing/ready.json"))
            .unwrap()
            .is_none());
    }

    #[test]
    fn invalid_health_urls_are_not_ready() {
        assert!(!health_ok("https://127.0.0.1:1"));
        assert!(!health_ok("http://example.com"));
    }
}
