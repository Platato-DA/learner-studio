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

fn copy_pipe<R: Read + Send + 'static>(reader: R, path: PathBuf, redact_handshake: bool) {
    thread::spawn(move || {
        if let Some(parent) = path.parent() {
            let _ = fs::create_dir_all(parent);
        }
        let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) else {
            return;
        };
        for line in BufReader::new(reader).lines() {
            let Ok(line) = line else { break };
            if redact_handshake && line.starts_with("LEARNER_STUDIO_DESKTOP_READY ") {
                let _ = writeln!(
                    file,
                    "LEARNER_STUDIO_DESKTOP_READY <redacted; see transient ready file>"
                );
            } else {
                let _ = writeln!(file, "{line}");
            }
            let _ = file.flush();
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
