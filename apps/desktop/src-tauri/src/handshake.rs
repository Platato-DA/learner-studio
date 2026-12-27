use std::collections::BTreeSet;
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::Duration;

use serde::Deserialize;
use url::Url;

use crate::urls::{health_url, is_loopback_http_url, origin_key};

#[derive(Debug, Clone, Deserialize)]
pub struct ReadyPayload {
    pub url: String,
    pub bootstrap_url: String,
    pub backend_url: String,
    pub frontend_port: u16,
    pub backend_port: u16,
    pub launcher_pid: u32,
    #[serde(default)]
    pub pids: serde_json::Map<String, serde_json::Value>,
    #[serde(default)]
    pub home: Option<String>,
}

#[derive(Debug, Clone)]
pub struct ValidatedReady {
    pub bootstrap_url: Url,
    pub backend_url: Url,
    pub studio_url: Url,
    pub allowed_origins: BTreeSet<String>,
}

fn parse_loopback(field: &str, value: &str) -> Result<Url, String> {
    let url = Url::parse(value)
        .map_err(|error| format!("ready payload {field} is not a URL: {error}"))?;
    if url.scheme() != "http" || !is_loopback_http_url(&url) {
        return Err(format!(
            "ready payload {field} must be a loopback http URL, got {value}"
        ));
    }
    Ok(url)
}

#[cfg(test)]
pub fn validate_ready_json(bytes: &[u8]) -> Result<ValidatedReady, String> {
    let payload: ReadyPayload = serde_json::from_slice(bytes)
        .map_err(|error| format!("ready payload is not valid JSON: {error}"))?;
    validate_payload(&payload)
}

pub fn validate_payload(payload: &ReadyPayload) -> Result<ValidatedReady, String> {
    let frontend_url = parse_loopback("url", &payload.url)?;
    let bootstrap_url = parse_loopback("bootstrap_url", &payload.bootstrap_url)?;
    let backend_url = parse_loopback("backend_url", &payload.backend_url)?;

    if bootstrap_url.path() != "/api/auth/local-bootstrap" {
        return Err(format!(
            "ready payload bootstrap_url has unexpected path {}",
            bootstrap_url.path()
        ));
    }
    if !bootstrap_url
        .query_pairs()
        .any(|(name, value)| name == "token" && !value.is_empty())
    {
        return Err("ready payload bootstrap_url does not contain a non-empty token".to_string());
    }
    if payload.frontend_port == 0 || payload.backend_port == 0 {
        return Err("ready payload ports must be non-zero".to_string());
    }
    if payload.frontend_port == payload.backend_port {
        return Err("Backend and frontend ports must be different.".to_string());
    }
    if frontend_url.port_or_known_default() != Some(payload.frontend_port) {
        return Err("ready payload url does not match frontend_port".to_string());
    }
    if bootstrap_url.origin() != frontend_url.origin() {
        return Err("ready payload bootstrap_url must use the frontend origin".to_string());
    }
    if backend_url.port_or_known_default() != Some(payload.backend_port) {
        return Err("ready payload backend_url does not match backend_port".to_string());
    }
    if payload.launcher_pid == 0 {
        return Err("ready payload launcher_pid must be non-zero".to_string());
    }
    if payload.pids.values().any(|pid| {
        pid.as_u64()
            .is_none_or(|pid| pid == 0 || pid > u32::MAX as u64)
    }) {
        return Err("ready payload pids must be positive integer process IDs".to_string());
    }
    if payload.home.as_deref().is_some_and(str::is_empty) {
        return Err("ready payload home must not be empty".to_string());
    }

    let mut allowed_origins = BTreeSet::new();
    for url in [&frontend_url, &bootstrap_url, &backend_url] {
        if let Some(origin) = origin_key(url) {
            allowed_origins.insert(origin);
        }
    }
    if allowed_origins.is_empty() {
        return Err("ready payload did not produce any loopback origins".to_string());
    }

    // Validate that the backend URL can be converted into the health endpoint
    // used by the startup probe; the probe itself rebuilds it when needed.
    health_url(payload.backend_url.as_str())?;
    Ok(ValidatedReady {
        bootstrap_url,
        backend_url,
        studio_url: frontend_url
            .join("/studio")
            .map_err(|error| error.to_string())?,
        allowed_origins,
    })
}

/// Perform a bounded HTTP GET. The handshake is strictly loopback HTTP,
/// so pulling in a TLS-capable asynchronous client would add cost without capability.
pub fn http_get_success(url: &Url, timeout: Duration) -> Result<(), String> {
    if url.scheme() != "http" {
        return Err("health probe only supports plain loopback http".to_string());
    }
    let host = url
        .host_str()
        .ok_or_else(|| "health URL has no host".to_string())?;
    let port = url.port_or_known_default().unwrap_or(80);
    let host_for_connect = if host.starts_with('[') && host.ends_with(']') {
        host.trim_matches(['[', ']']).to_string()
    } else {
        host.to_string()
    };
    let mut resolved = (host_for_connect.as_str(), port)
        .to_socket_addrs()
        .map_err(|error| format!("could not resolve health endpoint: {error}"))?;
    let address = resolved
        .next()
        .ok_or_else(|| "health endpoint did not resolve to an address".to_string())?;
    let mut stream = TcpStream::connect_timeout(&address, timeout)
        .map_err(|error| format!("could not connect to health endpoint: {error}"))?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));

    let mut path = url.path().to_string();
    if let Some(query) = url.query() {
        path.push('?');
        path.push_str(query);
    }
    let request = format!(
        "GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUser-Agent: learner-studio-desktop/0.1\r\nConnection: close\r\n\r\n"
    );
    stream
        .write_all(request.as_bytes())
        .map_err(|error| format!("could not write health request: {error}"))?;
    let studio = url.path() == "/studio";
    let mut response = Vec::new();
    stream
        .take(if studio { 64 * 1024 } else { 128 })
        .read_to_end(&mut response)
        .map_err(|error| format!("could not read health response: {error}"))?;
    if response.is_empty() {
        return Err("health endpoint closed without a response".to_string());
    }
    let head = String::from_utf8_lossy(&response);
    let status = head
        .split_whitespace()
        .nth(1)
        .and_then(|value| value.parse::<u16>().ok())
        .ok_or_else(|| "health endpoint returned a malformed HTTP status".to_string())?;
    if studio {
        let (headers, body) = head.split_once("\r\n\r\n").unwrap_or_default();
        let html = headers.lines().any(|line| {
            line.split_once(':').is_some_and(|(name, value)| {
                name.eq_ignore_ascii_case("content-type")
                    && value
                        .split(';')
                        .next()
                        .unwrap_or_default()
                        .trim()
                        .eq_ignore_ascii_case("text/html")
            })
        });
        if status != 200 || !html || !body.contains("/_next/static/") {
            return Err("frontend did not return the Studio page".to_string());
        }
    }
    if (200..400).contains(&status) {
        Ok(())
    } else {
        Err(format!("health endpoint returned HTTP {status}"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn payload() -> serde_json::Value {
        serde_json::json!({
            "url": "http://127.0.0.1:4390",
            "bootstrap_url": "http://127.0.0.1:4390/api/auth/local-bootstrap?token=abc&next=/studio",
            "backend_url": "http://127.0.0.1:4321",
            "frontend_port": 4390,
            "backend_port": 4321,
            "launcher_pid": 123,
            "pids": {"backend": 124, "frontend": 125},
            "home": "/tmp/study"
        })
    }

    #[test]
    fn valid_payload_produces_loopback_origins_and_urls() {
        let bytes = serde_json::to_vec(&payload()).unwrap();
        let ready = validate_ready_json(&bytes).unwrap();
        assert_eq!(ready.backend_url.as_str(), "http://127.0.0.1:4321/");
        assert!(ready.allowed_origins.contains("http://127.0.0.1:4390"));
        assert!(ready.allowed_origins.contains("http://127.0.0.1:4321"));
    }

    #[test]
    fn rejects_non_loopback_bootstrap_and_missing_token() {
        let mut value = payload();
        value["bootstrap_url"] =
            serde_json::json!("https://example.com/api/auth/local-bootstrap?token=x");
        assert!(validate_ready_json(&serde_json::to_vec(&value).unwrap()).is_err());

        let mut value = payload();
        value["bootstrap_url"] =
            serde_json::json!("http://127.0.0.1:4390/api/auth/local-bootstrap?next=/studio");
        assert!(validate_ready_json(&serde_json::to_vec(&value).unwrap())
            .unwrap_err()
            .contains("token"));
    }

    #[test]
    fn rejects_same_port_even_when_both_urls_match() {
        let mut value = payload();
        value["backend_url"] = value["url"].clone();
        value["backend_port"] = value["frontend_port"].clone();
        assert!(validate_ready_json(&serde_json::to_vec(&value).unwrap())
            .unwrap_err()
            .contains("ports must be different"));
    }

    #[test]
    fn rejects_port_mismatch_and_wrong_bootstrap_path() {
        let mut value = payload();
        value["frontend_port"] = serde_json::json!(4400);
        assert!(validate_ready_json(&serde_json::to_vec(&value).unwrap()).is_err());

        let mut value = payload();
        value["bootstrap_url"] = serde_json::json!("http://127.0.0.1:4390/login?token=x");
        assert!(validate_ready_json(&serde_json::to_vec(&value).unwrap()).is_err());

        let mut value = payload();
        value["bootstrap_url"] =
            serde_json::json!("http://127.0.0.1:4321/api/auth/local-bootstrap?token=x");
        assert!(validate_ready_json(&serde_json::to_vec(&value).unwrap()).is_err());
    }

    #[test]
    fn parses_ipv6_loopback() {
        let mut value = payload();
        value["url"] = serde_json::json!("http://[::1]:4390");
        value["bootstrap_url"] =
            serde_json::json!("http://[::1]:4390/api/auth/local-bootstrap?token=x");
        value["backend_url"] = serde_json::json!("http://[::1]:4321");
        let ready = validate_ready_json(&serde_json::to_vec(&value).unwrap()).unwrap();
        assert!(ready.allowed_origins.contains("http://[::1]:4390"));
    }
}
