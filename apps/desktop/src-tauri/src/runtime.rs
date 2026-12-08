use std::env;
use std::ffi::OsString;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RuntimeSource {
    EnvironmentOverride,
    PackagedResources,
    SourceCheckout,
}

#[derive(Debug, Clone)]
pub struct RuntimeResolution {
    pub repository: PathBuf,
    pub python: PathBuf,
    pub home: PathBuf,
    pub source: RuntimeSource,
}

#[derive(Debug, Clone, Default)]
pub struct RuntimeOverrides {
    pub repository: Option<PathBuf>,
    pub python: Option<PathBuf>,
    pub home: Option<PathBuf>,
}

impl RuntimeOverrides {
    pub fn from_env() -> Self {
        Self {
            repository: env::var_os("LEARNER_STUDIO_REPO").map(PathBuf::from),
            python: env::var_os("LEARNER_STUDIO_PYTHON").map(PathBuf::from),
            home: env::var_os("LEARNER_STUDIO_HOME").map(PathBuf::from),
        }
    }
}

fn is_repository(path: &Path) -> bool {
    path.join("deeptutor_cli/main.py").is_file()
        && path.join("deeptutor/runtime/launcher.py").is_file()
}

fn executable_exists(path: &Path) -> bool {
    path.is_file()
}

#[cfg(debug_assertions)]
fn compile_time_repository() -> Option<PathBuf> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .canonicalize()
        .ok()?;
    is_repository(&root).then_some(root)
}

#[cfg(not(debug_assertions))]
fn compile_time_repository() -> Option<PathBuf> {
    None
}

fn packaged_runtime_root(resource_dir: &Path) -> Option<PathBuf> {
    let root = resource_dir.join("runtime");
    is_packaged_runtime(&root).then_some(root)
}

#[cfg(windows)]
fn bundled_python(root: &Path) -> PathBuf {
    root.join("venv").join("Scripts").join("python.exe")
}

#[cfg(not(windows))]
fn bundled_python(root: &Path) -> PathBuf {
    root.join("venv").join("bin").join("python")
}

pub fn is_packaged_runtime(root: &Path) -> bool {
    bundled_python(root).is_file() && root.join("python").is_dir() && root.join("node").is_dir()
}

#[cfg(windows)]
pub fn repair_windows_venv_home(root: &Path) -> Result<(), String> {
    use std::fs;

    let configuration = root.join("venv").join("pyvenv.cfg");
    if !configuration.is_file() {
        return Err(format!(
            "packaged Windows Python environment is missing {}",
            configuration.display()
        ));
    }
    let base = root.join("python");
    let original = fs::read_to_string(&configuration)
        .map_err(|error| format!("read {}: {error}", configuration.display()))?;
    let expected_home = format!("home = {}", base.display());
    if original.lines().next() == Some(expected_home.as_str()) {
        return Ok(());
    }
    let mut repaired = format!("{expected_home}\n");
    for line in original.lines() {
        if !line.starts_with("home =") && !line.starts_with("home=") {
            repaired.push_str(line);
            repaired.push('\n');
        }
    }
    fs::write(&configuration, repaired)
        .map_err(|error| format!("repair {}: {error}", configuration.display()))
}

#[cfg(not(windows))]
pub fn repair_windows_venv_home(_root: &Path) -> Result<(), String> {
    Ok(())
}

#[cfg(target_os = "macos")]
fn platform_installed_home() -> PathBuf {
    dirs_home()
        .join("Library")
        .join("Application Support")
        .join("Learner Studio")
}

#[cfg(target_os = "windows")]
fn platform_installed_home() -> PathBuf {
    env::var_os("APPDATA")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .unwrap_or_else(|| dirs_home().join("AppData").join("Roaming"))
        .join("Learner Studio")
}

#[cfg(all(unix, not(target_os = "macos")))]
fn platform_installed_home() -> PathBuf {
    env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .unwrap_or_else(|| dirs_home().join(".local").join("share"))
        .join("learner-studio")
}

pub(crate) fn installed_home() -> PathBuf {
    env::var_os("DEEPTUTOR_HOME")
        .map(PathBuf::from)
        .filter(|path| !path.as_os_str().is_empty())
        .unwrap_or_else(platform_installed_home)
}

fn dirs_home() -> PathBuf {
    env::var_os("HOME")
        .or_else(|| env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

fn source_python(repository: &Path) -> PathBuf {
    #[cfg(windows)]
    let venv_python = repository.join(".venv").join("Scripts").join("python.exe");
    #[cfg(not(windows))]
    let venv_python = repository.join(".venv").join("bin").join("python");

    if executable_exists(&venv_python) {
        venv_python
    } else {
        PathBuf::from(if cfg!(windows) {
            "python.exe"
        } else {
            "python3"
        })
    }
}

pub fn resolve_runtime(
    resource_dir: Option<&Path>,
    overrides: &RuntimeOverrides,
) -> Result<RuntimeResolution, String> {
    if let Some(repository) = &overrides.repository {
        if !is_repository(repository) {
            return Err(format!(
                "LEARNER_STUDIO_REPO does not contain the Learner Studio backend: {}",
                repository.display()
            ));
        }
        let python = overrides
            .python
            .clone()
            .unwrap_or_else(|| source_python(repository));
        let home = overrides.home.clone().unwrap_or_else(installed_home);
        return Ok(RuntimeResolution {
            repository: repository.clone(),
            python,
            home,
            source: RuntimeSource::EnvironmentOverride,
        });
    }

    if let Some(resource_dir) = resource_dir {
        if let Some(repository) = packaged_runtime_root(resource_dir) {
            repair_windows_venv_home(&repository)?;
            let python = overrides
                .python
                .clone()
                .unwrap_or_else(|| bundled_python(&repository));
            let home = overrides.home.clone().unwrap_or_else(installed_home);
            return Ok(RuntimeResolution {
                repository,
                python,
                home,
                source: RuntimeSource::PackagedResources,
            });
        }
    }

    if let Some(repository) = compile_time_repository() {
        let python = overrides
            .python
            .clone()
            .unwrap_or_else(|| source_python(&repository));
        // Source runs intentionally use the checkout as the runtime home, matching the Python launcher.
        let home = overrides.home.clone().unwrap_or(repository.clone());
        return Ok(RuntimeResolution {
            repository,
            python,
            home,
            source: RuntimeSource::SourceCheckout,
        });
    }

    Err(
        "Could not locate the Learner Studio runtime. Set LEARNER_STUDIO_REPO to a source checkout or install the packaged runtime resources."
            .to_string(),
    )
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SpawnPlan {
    pub program: OsString,
    pub args: Vec<OsString>,
    pub current_dir: PathBuf,
    pub home: PathBuf,
}

pub fn spawn_plan(runtime: &RuntimeResolution, ready_file: &Path) -> SpawnPlan {
    SpawnPlan {
        program: runtime.python.clone().into_os_string(),
        args: vec![
            OsString::from("-m"),
            OsString::from("deeptutor_cli.main"),
            OsString::from("start"),
            OsString::from("--home"),
            runtime.home.clone().into_os_string(),
            OsString::from("--desktop"),
            OsString::from("--no-browser"),
            OsString::from("--ready-file"),
            ready_file.as_os_str().to_os_string(),
        ],
        current_dir: runtime.repository.clone(),
        home: runtime.home.clone(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_root(name: &str) -> PathBuf {
        let path = env::temp_dir().join(format!(
            "learner-studio-runtime-test-{}-{}",
            name,
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(path.join("deeptutor_cli")).unwrap();
        fs::create_dir_all(path.join("deeptutor/runtime")).unwrap();
        fs::write(path.join("deeptutor_cli/main.py"), "").unwrap();
        fs::write(path.join("deeptutor/runtime/launcher.py"), "").unwrap();
        path
    }

    #[test]
    fn environment_repository_must_contain_backend() {
        let missing = PathBuf::from("/definitely/not/learner-studio");
        let overrides = RuntimeOverrides {
            repository: Some(missing),
            ..RuntimeOverrides::default()
        };
        assert!(resolve_runtime(None, &overrides)
            .unwrap_err()
            .contains("LEARNER_STUDIO_REPO"));
    }

    #[test]
    fn environment_override_builds_resolution() {
        let root = temp_root("override");
        let home = root.join("home");
        let python = root.join("python3");
        let overrides = RuntimeOverrides {
            repository: Some(root.clone()),
            python: Some(python.clone()),
            home: Some(home.clone()),
        };
        let resolved = resolve_runtime(None, &overrides).unwrap();
        assert_eq!(resolved.repository, root);
        assert_eq!(resolved.python, python);
        assert_eq!(resolved.home, home);
        assert_eq!(resolved.source, RuntimeSource::EnvironmentOverride);
    }

    fn write_packaged_runtime(runtime: &Path) {
        #[cfg(windows)]
        let venv_python = runtime.join("venv/Scripts/python.exe");
        #[cfg(not(windows))]
        let venv_python = runtime.join("venv/bin/python");
        fs::create_dir_all(venv_python.parent().unwrap()).unwrap();
        fs::write(venv_python, "").unwrap();
        fs::create_dir_all(runtime.join("python")).unwrap();
        fs::create_dir_all(runtime.join("node")).unwrap();
    }

    #[test]
    fn packaged_runtime_is_preferred_before_compile_time_checkout() {
        let resources = temp_root("packaged");
        let runtime = resources.join("runtime");
        fs::create_dir_all(&runtime).unwrap();
        write_packaged_runtime(&runtime);
        let home = resources.join("home");
        let resolved = resolve_runtime(
            Some(&resources),
            &RuntimeOverrides {
                home: Some(home.clone()),
                ..RuntimeOverrides::default()
            },
        )
        .unwrap();
        assert_eq!(resolved.repository, runtime);
        assert_eq!(resolved.source, RuntimeSource::PackagedResources);
        assert_eq!(resolved.home, home);
    }

    #[cfg(not(debug_assertions))]
    #[test]
    fn release_never_uses_compile_time_repository() {
        assert_eq!(compile_time_repository(), None);
    }

    #[test]
    fn spawn_plan_uses_machine_desktop_contract() {
        let runtime = RuntimeResolution {
            repository: PathBuf::from("/repo"),
            python: PathBuf::from("/repo/.venv/bin/python"),
            home: PathBuf::from("/home/user"),
            source: RuntimeSource::SourceCheckout,
        };
        let plan = spawn_plan(&runtime, Path::new("/tmp/ready.json"));
        assert_eq!(plan.home, runtime.home);
        let args: Vec<String> = plan
            .args
            .iter()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect();
        assert_eq!(plan.program, OsString::from("/repo/.venv/bin/python"));
        assert_eq!(plan.current_dir, PathBuf::from("/repo"));
        assert_eq!(
            args,
            vec![
                "-m",
                "deeptutor_cli.main",
                "start",
                "--home",
                "/home/user",
                "--desktop",
                "--no-browser",
                "--ready-file",
                "/tmp/ready.json"
            ]
        );
    }
}
