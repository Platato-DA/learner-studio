use std::fs;

use serde::Serialize;
use tauri::AppHandle;
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;
use url::Url;

use crate::urls::sanitize_file_name;

pub fn should_handle_native_download(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https")
}

fn percent_decode(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut output = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' && index + 2 < bytes.len() {
            let high = (bytes[index + 1] as char).to_digit(16);
            let low = (bytes[index + 2] as char).to_digit(16);
            if let (Some(high), Some(low)) = (high, low) {
                output.push(((high << 4) + low) as u8);
                index += 3;
                continue;
            }
        }
        output.push(if bytes[index] == b'+' {
            b' '
        } else {
            bytes[index]
        });
        index += 1;
    }
    String::from_utf8_lossy(&output).into_owned()
}

pub fn file_name_from_url(url: &Url) -> String {
    url.path_segments()
        .and_then(|mut segments| segments.next_back())
        .filter(|segment| !segment.is_empty())
        .map(|segment| sanitize_file_name(&percent_decode(segment)))
        .unwrap_or_else(|| "download".to_string())
}

#[derive(Debug, Clone, Serialize)]
pub struct SaveBlobResult {
    pub saved: bool,
    pub path: Option<String>,
}

fn bytes_from_body(body: &tauri::ipc::InvokeBody) -> Result<Vec<u8>, String> {
    match body {
        tauri::ipc::InvokeBody::Raw(bytes) => Ok(bytes.clone()),
        // Linux IPC can deliver raw bytes as a JSON array when the optional
        // linux-ipc-protocol feature is not enabled. Accept that transport too.
        tauri::ipc::InvokeBody::Json(serde_json::Value::Array(values)) => values
            .iter()
            .map(|value| {
                value
                    .as_u64()
                    .filter(|number| *number <= u8::MAX as u64)
                    .map(|number| number as u8)
                    .ok_or_else(|| {
                        "binary export JSON payload contains a non-byte value".to_string()
                    })
            })
            .collect(),
        _ => Err("binary export must carry raw bytes".to_string()),
    }
}

fn export_file_name_header(request: &tauri::ipc::Request<'_>) -> String {
    request
        .headers()
        .get("x-file-name")
        .and_then(|value| value.to_str().ok())
        .map(percent_decode)
        .filter(|name| !name.trim().is_empty())
        .unwrap_or_else(|| "download".to_string())
}

#[tauri::command]
pub async fn save_blob_export(
    app: AppHandle,
    request: tauri::ipc::Request<'_>,
) -> Result<SaveBlobResult, String> {
    let bytes = bytes_from_body(request.body())?;
    if bytes.len() > 512 * 1024 * 1024 {
        return Err("the export is larger than the 512 MB desktop bridge limit".to_string());
    }
    let file_name = sanitize_file_name(&export_file_name_header(&request));

    let Some(file_path) = app
        .dialog()
        .file()
        .set_file_name(&file_name)
        .blocking_save_file()
    else {
        return Ok(SaveBlobResult {
            saved: false,
            path: None,
        });
    };
    let path = file_path
        .into_path()
        .map_err(|error| format!("the selected save location is not a filesystem path: {error}"))?;
    fs::write(&path, &bytes)
        .map_err(|error| format!("could not write {}: {error}", path.display()))?;
    let _ = app.opener().reveal_item_in_dir(&path);
    Ok(SaveBlobResult {
        saved: true,
        path: Some(path.to_string_lossy().into_owned()),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn derives_file_name_from_url_path() {
        assert_eq!(
            file_name_from_url(
                &Url::parse("http://127.0.0.1:4390/files/course%20notes.pdf?x=1").unwrap()
            ),
            "course notes.pdf"
        );
        assert_eq!(
            file_name_from_url(&Url::parse("http://127.0.0.1:4390/").unwrap()),
            "download"
        );
    }

    #[test]
    fn native_downloads_are_only_http() {
        assert!(should_handle_native_download(
            &Url::parse("https://example.com/a.zip").unwrap()
        ));
        assert!(!should_handle_native_download(
            &Url::parse("blob:http://127.0.0.1/a").unwrap()
        ));
        assert!(!should_handle_native_download(
            &Url::parse("data:text/plain,a").unwrap()
        ));
    }

    #[test]
    fn percent_decodes_file_names() {
        assert_eq!(
            percent_decode("course%20notes%20%E4%B8%AD%E6%96%87.md"),
            "course notes 中文.md"
        );
        assert_eq!(percent_decode("a+b"), "a b");
    }

    #[test]
    fn json_byte_arrays_are_accepted_for_linux_ipc_fallback() {
        let body = tauri::ipc::InvokeBody::Json(serde_json::json!([1, 2, 255]));
        assert_eq!(bytes_from_body(&body).unwrap(), vec![1, 2, 255]);
        let invalid = tauri::ipc::InvokeBody::Json(serde_json::json!([256]));
        assert!(bytes_from_body(&invalid).is_err());
    }
}
