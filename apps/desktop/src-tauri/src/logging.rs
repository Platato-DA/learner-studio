use std::fs::{self, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::Child;
use std::thread;
use std::time::{SystemTime, UNIX_EPOCH};

pub fn log_dir_for_home(home: &Path) -> PathBuf {
    home.join("data").join("user").join("logs")
}

pub fn ensure_log_dir(home: &Path) -> io::Result<PathBuf> {
    let directory = log_dir_for_home(home);
    fs::create_dir_all(&directory)?;
    Ok(directory)
}

fn timestamp() -> String {
    // Avoid a chrono dependency in the shell. The exact line ordering matters more
    // than local time formatting here; include a sortable UTC-adjacent timestamp.
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    format!("{seconds}")
}

pub fn append_log(path: &Path, message: &str) {
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(file, "[{}] [desktop-shell] {}", timestamp(), message);
    }
}

fn redact_tokens(line: &str) -> String {
    let bytes = line.as_bytes();
    let mut output = String::with_capacity(line.len());
    let mut position = 0;
    while position + "token=".len() <= bytes.len() {
        let Some(offset) = bytes[position..]
            .windows("token=".len())
            .position(|window| window.eq_ignore_ascii_case(b"token="))
        else {
            break;
        };
        let start = position + offset;
        output.push_str(&line[position..start + "token=".len()]);
        let value_start = start + "token=".len();
        let mut end = value_start;
        if end < bytes.len() && matches!(bytes[end], b'\'' | b'"') {
            let quote = bytes[end];
            end += 1;
            while end < bytes.len() && bytes[end] != quote {
                end += 1;
            }
            end = (end + 1).min(bytes.len());
        } else {
            while end < bytes.len()
                && !matches!(
                    bytes[end],
                    b'&' | b'\'' | b'"' | b' ' | b'\t' | b'\r' | b'\n'
                )
            {
                end += 1;
            }
        }
        output.push_str("<redacted>");
        position = end;
    }
    output.push_str(&line[position..]);
    output
}

fn redacted_pipe_line(line: &str, redact_handshake: bool) -> String {
    if redact_handshake && line.starts_with("LEARNER_STUDIO_DESKTOP_READY ") {
        return "LEARNER_STUDIO_DESKTOP_READY <redacted; see transient ready file>".to_string();
    }
    redact_tokens(line)
}

fn copy_pipe<R: Read + Send + 'static>(reader: R, path: PathBuf, redact_handshake: bool) {
    thread::spawn(move || {
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        let mut file = OpenOptions::new().create(true).append(true).open(path).ok();
        let mut reader = BufReader::new(reader);
        let mut buffer = Vec::new();
        loop {
            buffer.clear();
            let Ok(count) = reader.read_until(b'\n', &mut buffer) else {
                break;
            };
            if count == 0 {
                break;
            }
            if buffer.ends_with(b"\n") {
                buffer.pop();
                if buffer.ends_with(b"\r") {
                    buffer.pop();
                }
            }
            let line = String::from_utf8_lossy(&buffer);
            if let Some(file) = file.as_mut() {
                let redacted = redacted_pipe_line(&line, redact_handshake);
                let _ = writeln!(file, "{redacted}");
                let _ = file.flush();
            }
        }
    });
}

/// The launcher writes its machine handshake to stdout and human diagnostics to
/// stderr. Both are retained beside the application's existing user logs rather
/// than being discarded in the GUI process.
pub fn drain_child_output(child: &mut Child, directory: &Path) {
    if let Some(stdout) = child.stdout.take() {
        copy_pipe(stdout, directory.join("desktop-sidecar.stdout.log"), true);
    }
    if let Some(stderr) = child.stderr.take() {
        copy_pipe(stderr, directory.join("desktop-sidecar.stderr.log"), false);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;
    use std::sync::{
        atomic::{AtomicUsize, Ordering},
        Arc,
    };
    use std::time::Duration;

    fn temp_log_path(name: &str) -> (PathBuf, PathBuf) {
        let root = std::env::temp_dir().join(format!(
            "learner-studio-copy-pipe-test-{}-{}",
            name,
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let path = root.join("desktop-sidecar.stdout.log");
        (root, path)
    }

    fn wait_for_log_content(path: &Path, expected: &str) -> bool {
        for _ in 0..200 {
            if fs::read_to_string(path)
                .map(|content| content.contains(expected))
                .unwrap_or(false)
            {
                return true;
            }
            thread::sleep(Duration::from_millis(10));
        }
        false
    }

    #[test]
    fn copy_pipe_lossy_decodes_non_utf8_and_keeps_draining() {
        for (name, legacy_bytes) in [("gbk", &[0xA1, 0xA4][..]), ("cp1252", &[0xB7][..])] {
            let (_root, path) = temp_log_path(name);
            let mut input = Vec::new();
            input.extend_from_slice(b"before\r\n");
            input.extend_from_slice(legacy_bytes);
            input.extend_from_slice(b"\r\n");
            input.extend_from_slice(
                b"LEARNER_STUDIO_DESKTOP_READY {\"token\":\"secret-token\"}\r\n",
            );
            input.extend_from_slice(b"after\r\n");

            copy_pipe(Cursor::new(input), path.clone(), true);

            assert!(
                wait_for_log_content(&path, "after"),
                "copy_pipe stopped draining after non-UTF-8 bytes"
            );
            let content = fs::read_to_string(path).unwrap();
            assert!(content.contains("before\n"));
            assert!(content.contains('�'));
            assert!(content
                .contains("LEARNER_STUDIO_DESKTOP_READY <redacted; see transient ready file>"));
            assert!(!content.contains("secret-token"));
            assert!(content.contains("after\n"));
            assert!(!content.contains('\r'));
        }
    }

    struct CountingReader {
        inner: Cursor<Vec<u8>>,
        read_bytes: Arc<AtomicUsize>,
    }

    impl Read for CountingReader {
        fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
            let count = self.inner.read(buffer)?;
            self.read_bytes.fetch_add(count, Ordering::SeqCst);
            Ok(count)
        }
    }

    #[test]
    fn copy_pipe_drains_input_when_log_file_cannot_open() {
        let (root, _path) = temp_log_path("open-failure");
        fs::create_dir_all(&root).unwrap();
        let blocker = root.join("not-a-directory");
        fs::write(&blocker, "file blocks directory creation").unwrap();
        let input = b"first line\nsecond line\n".to_vec();
        let read_bytes = Arc::new(AtomicUsize::new(0));
        let reader = CountingReader {
            inner: Cursor::new(input.clone()),
            read_bytes: Arc::clone(&read_bytes),
        };

        copy_pipe(reader, blocker.join("out.log"), false);

        for _ in 0..200 {
            if read_bytes.load(Ordering::SeqCst) == input.len() {
                break;
            }
            thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(read_bytes.load(Ordering::SeqCst), input.len());
    }

    #[test]
    fn copy_pipe_redacts_token_values_on_stdout_and_stderr() {
        for (name, redact_handshake) in [("stdout", true), ("stderr", false)] {
            let (_root, path) = temp_log_path(name);
            let input = b"plain token=secret-one&next=1
TOKEN='quoted secret' next
"
            .to_vec();

            copy_pipe(Cursor::new(input), path.clone(), redact_handshake);

            assert!(wait_for_log_content(&path, "next=1"));
            let content = fs::read_to_string(path).unwrap();
            assert!(content.contains("token=<redacted>&next=1"));
            assert!(content.contains("TOKEN=<redacted>"));
            assert!(!content.contains("secret-one"));
            assert!(!content.contains("quoted secret"));
        }
    }

    #[test]
    fn log_dir_uses_existing_user_logs_tree() {
        assert_eq!(
            log_dir_for_home(Path::new("/study")),
            PathBuf::from("/study/data/user/logs")
        );
    }

    #[test]
    fn append_log_creates_parent_directories() {
        let root = std::env::temp_dir().join(format!(
            "learner-studio-log-test-{}",
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let path = root.join("data/user/logs/desktop-shell.log");
        append_log(&path, "hello");
        assert!(fs::read_to_string(path).unwrap().contains("hello"));
    }
}
