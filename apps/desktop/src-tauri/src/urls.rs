use std::collections::BTreeSet;

use url::{Host, Url};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NavigationAction {
    AllowInPlace,
    OpenExternal,
    Deny,
}

pub fn is_loopback_host(host: Option<Host<&str>>) -> bool {
    match host {
        Some(Host::Ipv4(address)) => address.octets()[0] == 127,
        Some(Host::Ipv6(address)) => address.is_loopback(),
        Some(Host::Domain(domain)) => {
            domain.eq_ignore_ascii_case("localhost")
                || domain.to_ascii_lowercase().ends_with(".localhost")
        }
        None => false,
    }
}

pub fn is_loopback_http_url(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https") && is_loopback_host(url.host())
}

pub fn origin_key(url: &Url) -> Option<String> {
    if matches!(url.scheme(), "http" | "https") && url.host().is_some() {
        Some(url.origin().ascii_serialization())
    } else {
        None
    }
}

fn is_tauri_app_url(url: &Url) -> bool {
    url.as_str() == "about:blank"
        || url.scheme() == "tauri"
        || (matches!(url.scheme(), "http" | "https")
            && url
                .host_str()
                .is_some_and(|host| host.eq_ignore_ascii_case("tauri.localhost")))
}

pub fn navigation_action(
    url: &Url,
    allowed_loopback_origins: &BTreeSet<String>,
) -> NavigationAction {
    if is_tauri_app_url(url) {
        return NavigationAction::AllowInPlace;
    }

    if matches!(url.scheme(), "http" | "https") {
        if origin_key(url).is_some_and(|origin| allowed_loopback_origins.contains(&origin)) {
            return NavigationAction::AllowInPlace;
        }
        if is_loopback_http_url(url) {
            return NavigationAction::Deny;
        }
        return NavigationAction::OpenExternal;
    }

    if matches!(url.scheme(), "mailto" | "tel") {
        return NavigationAction::OpenExternal;
    }

    NavigationAction::Deny
}

pub fn validated_external_url(input: &str) -> Result<Url, String> {
    let url = Url::parse(input).map_err(|error| format!("invalid external url: {error}"))?;
    if navigation_action(&url, &BTreeSet::new()) == NavigationAction::OpenExternal {
        Ok(url)
    } else {
        Err(format!("url is not allowed to open externally: {url}"))
    }
}

pub fn health_url(backend_url: &str) -> Result<Url, String> {
    let mut url =
        Url::parse(backend_url).map_err(|error| format!("invalid backend_url: {error}"))?;
    if url.scheme() != "http" || !is_loopback_http_url(&url) {
        return Err(format!(
            "backend_url must be a loopback http URL, got {backend_url}"
        ));
    }
    url.set_path("/health");
    url.set_query(None);
    url.set_fragment(None);
    Ok(url)
}

pub fn sanitize_file_name(input: &str) -> String {
    let mut output = input
        .chars()
        .map(|character| {
            if character.is_control()
                || matches!(
                    character,
                    '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|'
                )
            {
                '_'
            } else {
                character
            }
        })
        .collect::<String>();
    output = output.trim().trim_matches('.').trim().to_string();
    if output.is_empty() || output == "." || output == ".." {
        "download".to_string()
    } else {
        output.chars().take(180).collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn url(input: &str) -> Url {
        Url::parse(input).unwrap()
    }

    fn allowed() -> BTreeSet<String> {
        BTreeSet::from([
            "http://127.0.0.1:4321".to_string(),
            "http://127.0.0.1:4390".to_string(),
        ])
    }

    #[test]
    fn classifies_loopback_hosts() {
        assert!(is_loopback_http_url(&url("http://127.0.0.1:4321/studio")));
        assert!(is_loopback_http_url(&url("http://127.42.10.9/studio")));
        assert!(is_loopback_http_url(&url("http://localhost:4321/studio")));
        assert!(is_loopback_http_url(&url("http://[::1]:4321/studio")));
        assert!(!is_loopback_http_url(&url("https://example.com")));
    }

    #[test]
    fn origin_key_normalizes_default_ports() {
        assert_eq!(
            origin_key(&url("http://127.0.0.1:80/a")).unwrap(),
            "http://127.0.0.1"
        );
        assert_eq!(
            origin_key(&url("http://[::1]:4321/a")).unwrap(),
            "http://[::1]:4321"
        );
    }

    #[test]
    fn navigation_keeps_only_registered_loopback_origins_in_app() {
        let allowed = allowed();
        assert_eq!(
            navigation_action(&url("http://127.0.0.1:4321/studio?x=1"), &allowed),
            NavigationAction::AllowInPlace
        );
        assert_eq!(
            navigation_action(&url("http://127.0.0.1:9999/other"), &allowed),
            NavigationAction::Deny
        );
    }

    #[test]
    fn navigation_opens_external_http_and_blocks_blob_file_data() {
        let allowed = allowed();
        assert_eq!(
            navigation_action(&url("https://example.com/docs"), &allowed),
            NavigationAction::OpenExternal
        );
        assert_eq!(
            navigation_action(&url("mailto:team@example.com"), &allowed),
            NavigationAction::OpenExternal
        );
        for input in [
            "blob:http://127.0.0.1:4321/id",
            "data:text/plain,hello",
            "file:///tmp/a",
        ] {
            assert_eq!(
                navigation_action(&url(input), &allowed),
                NavigationAction::Deny
            );
        }
    }

    #[test]
    fn external_url_validation_accepts_only_external_or_contact_schemes() {
        assert_eq!(
            validated_external_url("https://example.com/docs")
                .unwrap()
                .as_str(),
            "https://example.com/docs"
        );
        assert!(validated_external_url("mailto:team@example.com").is_ok());
        for input in [
            "http://127.0.0.1:4321/studio",
            "http://localhost:4321/studio",
            "file:///tmp/a",
            "javascript:alert(1)",
            "data:text/plain,hello",
        ] {
            assert!(validated_external_url(input).is_err(), "{input}");
        }
    }

    #[test]
    fn tauri_shell_urls_are_internal() {
        let allowed = allowed();
        assert_eq!(
            navigation_action(&url("tauri://localhost/index.html"), &allowed),
            NavigationAction::AllowInPlace
        );
        assert_eq!(
            navigation_action(&url("http://tauri.localhost/index.html"), &allowed),
            NavigationAction::AllowInPlace
        );
    }

    #[test]
    fn backend_health_url_is_loopback_http_and_replaces_path() {
        assert_eq!(
            health_url("http://127.0.0.1:4390/api?x=1")
                .unwrap()
                .as_str(),
            "http://127.0.0.1:4390/health"
        );
        assert!(health_url("https://127.0.0.1:4390").is_err());
        assert!(health_url("http://example.com").is_err());
    }

    #[test]
    fn file_names_are_sanitized_without_paths_or_controls() {
        assert_eq!(sanitize_file_name("../notes/today?.md"), "_notes_today_.md");
        assert_eq!(
            sanitize_file_name("a/b\\c:d*e?f\"g<h>i|j"),
            "a_b_c_d_e_f_g_h_i_j"
        );
        assert_eq!(sanitize_file_name(" \u{0} "), "_");
        assert_eq!(sanitize_file_name(""), "download");
        assert_eq!(sanitize_file_name(".."), "download");
    }
}
