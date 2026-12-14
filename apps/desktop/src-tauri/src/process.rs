use std::io;
use std::process::{Child, Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use crate::runtime::SpawnPlan;

#[cfg(windows)]
pub struct JobHandle(windows_sys::Win32::Foundation::HANDLE);

#[cfg(windows)]
unsafe impl Send for JobHandle {}
#[cfg(windows)]
unsafe impl Sync for JobHandle {}

#[cfg(not(windows))]
#[derive(Debug, Clone, Copy)]
pub struct JobHandle;

#[cfg(windows)]
impl Drop for JobHandle {
    fn drop(&mut self) {
        unsafe {
            let _ = windows_sys::Win32::Foundation::CloseHandle(self.0);
        }
    }
}

pub struct SpawnedProcess {
    pub child: Child,
    pub job: Option<JobHandle>,
}

pub fn build_command(plan: &SpawnPlan) -> Command {
    let mut command = Command::new(&plan.program);
    command.args(&plan.args);
    command.current_dir(&plan.current_dir);
    command.stdin(Stdio::piped());
    command.stdout(Stdio::piped());
    command.stderr(Stdio::piped());
    command.env("PYTHONUNBUFFERED", "1");
    command.env("PYTHONDONTWRITEBYTECODE", "1");
    command.env("PYTHONIOENCODING", "utf-8:replace");
    command.env("DEEPTUTOR_HOME", &plan.home);

    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW);
    }

    command
}

#[cfg(windows)]
fn assign_kill_on_close_job(child: &Child) -> io::Result<Option<JobHandle>> {
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_BASIC_LIMIT_INFORMATION,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };
    use windows_sys::Win32::System::Threading::{
        OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE,
    };

    unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return Err(io::Error::last_os_error());
        }

        let mut information = JOBOBJECT_EXTENDED_LIMIT_INFORMATION {
            BasicLimitInformation: JOBOBJECT_BASIC_LIMIT_INFORMATION {
                PerProcessUserTimeLimit: 0,
                PerJobUserTimeLimit: 0,
                LimitFlags: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
                MinimumWorkingSetSize: 0,
                MaximumWorkingSetSize: 0,
                ActiveProcessLimit: 0,
                Affinity: 0,
                PriorityClass: 0,
                SchedulingClass: 0,
            },
            IoInfo: std::mem::zeroed(),
            ProcessMemoryLimit: 0,
            JobMemoryLimit: 0,
            PeakProcessMemoryUsed: 0,
            PeakJobMemoryUsed: 0,
        };

        let configured = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &mut information as *mut _ as *const _,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        if configured == 0 {
            let error = io::Error::last_os_error();
            CloseHandle(job);
            return Err(error);
        }

        let process: HANDLE = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, child.id());
        if process.is_null() {
            let error = io::Error::last_os_error();
            CloseHandle(job);
            return Err(error);
        }
        let assigned = AssignProcessToJobObject(job, process);
        let assignment_error = if assigned == 0 {
            Some(io::Error::last_os_error())
        } else {
            None
        };
        CloseHandle(process);
        if let Some(error) = assignment_error {
            CloseHandle(job);
            return Err(error);
        }

        Ok(Some(JobHandle(job)))
    }
}

pub fn spawn_sidecar(plan: &SpawnPlan) -> io::Result<SpawnedProcess> {
    let mut command = build_command(plan);
    #[allow(unused_mut)]
    let mut child = command.spawn()?;
    #[cfg(windows)]
    let job = match assign_kill_on_close_job(&child) {
        Ok(job) => job,
        Err(error) => {
            let _ = child.kill();
            let _ = child.wait();
            return Err(error);
        }
    };
    #[cfg(not(windows))]
    let job = None;
    Ok(SpawnedProcess { child, job })
}

pub fn close_stdin(child: &mut Child) {
    drop(child.stdin.take());
}

/// Both the startup monitor and shutdown must leave the Unix group leader
/// waitable. Reaping it releases the numeric PID before our last group signal.
#[cfg(unix)]
pub fn child_exited(child: &mut Child) -> io::Result<bool> {
    loop {
        // waitid may leave the buffer untouched when WNOHANG finds no event.
        let mut info: libc::siginfo_t = unsafe { std::mem::zeroed() };
        let result = unsafe {
            libc::waitid(
                libc::P_PID,
                child.id() as libc::id_t,
                &mut info,
                libc::WEXITED | libc::WNOHANG | libc::WNOWAIT,
            )
        };
        if result == 0 {
            return Ok(info.si_signo != 0);
        }
        let error = io::Error::last_os_error();
        if error.kind() != io::ErrorKind::Interrupted {
            return Err(error);
        }
    }
}

#[cfg(not(unix))]
pub fn child_exited(child: &mut Child) -> io::Result<bool> {
    child.try_wait().map(|status| status.is_some())
}

#[cfg(unix)]
fn signal_process_group(pid: u32, signal: libc::c_int) -> bool {
    let group = pid as libc::pid_t;
    group > 1 && unsafe { group != libc::getpgrp() && libc::killpg(group, signal) == 0 }
}

/// Close stdin first (the launcher's graceful desktop shutdown contract), then
/// escalate to the platform process-tree mechanism after a bounded wait.
pub fn terminate_child_tree(
    child: &mut Child,
    #[cfg_attr(not(windows), allow(unused_variables))] job: Option<&JobHandle>,
) {
    close_stdin(child);
    let deadline = Instant::now() + Duration::from_secs(12);
    while Instant::now() < deadline {
        match child_exited(child) {
            Ok(false) => thread::sleep(Duration::from_millis(50)),
            #[cfg(not(unix))]
            Ok(true) => return,
            _ => break,
        }
    }

    #[cfg(unix)]
    {
        // build_command creates a private group with PGID == child PID.
        // ECHILD (already reaped) means we no longer own that number.
        let pid = child.id();
        if child_exited(child).is_ok() && signal_process_group(pid, libc::SIGTERM) {
            let term_deadline = Instant::now() + Duration::from_millis(1200);
            while Instant::now() < term_deadline && signal_process_group(pid, 0) {
                thread::sleep(Duration::from_millis(50));
            }
            if child_exited(child).is_ok() {
                signal_process_group(pid, libc::SIGKILL);
            }
        }
    }

    #[cfg(windows)]
    {
        if let Some(job) = job {
            unsafe {
                let _ = windows_sys::Win32::System::JobObjects::TerminateJobObject(job.0, 1);
            }
        }
    }

    if matches!(child.try_wait(), Ok(None)) {
        let _ = child.kill();
    }
    let _ = child.wait();
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::{spawn_plan, RuntimeResolution, RuntimeSource};
    use std::ffi::{OsStr, OsString};
    #[cfg(unix)]
    use std::fs;
    use std::path::{Path, PathBuf};

    #[cfg(unix)]
    fn unix_pid_alive(pid: u32) -> bool {
        unsafe {
            libc::kill(pid as libc::pid_t, 0) == 0
                || io::Error::last_os_error().raw_os_error() == Some(libc::EPERM)
        }
    }

    #[cfg(unix)]
    #[test]
    fn process_group_signal_reaches_shell_descendants() {
        use std::os::unix::process::CommandExt;

        let unique = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|duration| duration.as_nanos())
            .unwrap_or_default();
        let pid_path = std::env::temp_dir().join(format!(
            "learner-studio-process-group-{}-{unique}.pid",
            std::process::id()
        ));
        let mut command = Command::new("sh");
        command
            .arg("-c")
            .arg("sleep 30 & echo $! > \"$LEARNER_STUDIO_TEST_PID_FILE\"; wait")
            .env("LEARNER_STUDIO_TEST_PID_FILE", &pid_path)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .process_group(0);
        let mut child = command.spawn().expect("spawn shell process-group fixture");

        let mut sleep_pid = None;
        let pid_deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < pid_deadline {
            if let Ok(raw) = fs::read_to_string(&pid_path) {
                if let Ok(pid) = raw.trim().parse::<u32>() {
                    sleep_pid = Some(pid);
                    break;
                }
            }
            thread::sleep(Duration::from_millis(10));
        }
        let Some(sleep_pid) = sleep_pid else {
            signal_process_group(child.id(), libc::SIGKILL);
            let _ = child.kill();
            let _ = child.wait();
            let _ = fs::remove_file(&pid_path);
            panic!("shell process-group fixture did not report its sleep child");
        };

        signal_process_group(child.id(), libc::SIGTERM);
        let term_deadline = Instant::now() + Duration::from_secs(2);
        let mut exited_by_term = false;
        while Instant::now() < term_deadline {
            match child.try_wait() {
                Ok(Some(_)) => {
                    exited_by_term = true;
                    break;
                }
                Ok(None) => thread::sleep(Duration::from_millis(10)),
                Err(_) => break,
            }
        }
        if !exited_by_term {
            signal_process_group(child.id(), libc::SIGKILL);
            let _ = child.kill();
            let _ = child.wait();
        }

        let descendant_deadline = Instant::now() + Duration::from_secs(2);
        while unix_pid_alive(sleep_pid) && Instant::now() < descendant_deadline {
            thread::sleep(Duration::from_millis(10));
        }
        let descendant_alive = unix_pid_alive(sleep_pid);
        let _ = fs::remove_file(&pid_path);

        assert!(exited_by_term, "shell did not exit after SIGTERM");
        assert!(!descendant_alive, "sleep descendant survived SIGTERM");
    }

    #[cfg(unix)]
    #[test]
    fn shutdown_reaches_descendants_after_leader_exit() {
        use std::io::{BufRead, BufReader};

        for trap in ["", "trap '' TERM;"] {
            // Install the disposition before forking, so the child's PID
            // announcement is also a readiness barrier for the signal test.
            let script = format!("{trap} sleep 30 & echo $!; exit 1");
            let mut child = spawn_sidecar(&SpawnPlan {
                program: "sh".into(),
                args: vec!["-c".into(), script.into()],
                current_dir: std::env::temp_dir(),
                home: std::env::temp_dir(),
            })
            .unwrap()
            .child;
            let mut line = String::new();
            BufReader::new(child.stdout.take().unwrap())
                .read_line(&mut line)
                .unwrap();
            let pid: u32 = line.trim().parse().unwrap();
            let deadline = Instant::now() + Duration::from_secs(2);
            while !child_exited(&mut child).unwrap() && Instant::now() < deadline {
                thread::sleep(Duration::from_millis(10));
            }
            assert!(child_exited(&mut child).unwrap());
            assert!(unix_pid_alive(pid));
            terminate_child_tree(&mut child, None);
            let deadline = Instant::now() + Duration::from_secs(2);
            while unix_pid_alive(pid) && Instant::now() < deadline {
                thread::sleep(Duration::from_millis(10));
            }
            assert!(!unix_pid_alive(pid), "surviving descendant with {trap}");
            assert_eq!(child.wait().unwrap().code(), Some(1));
            assert_eq!(
                child_exited(&mut child).unwrap_err().raw_os_error(),
                Some(libc::ECHILD)
            );
        }
    }

    #[cfg(unix)]
    #[test]
    fn caller_group_is_never_a_signal_target() {
        assert!(!signal_process_group(unsafe { libc::getpgrp() } as u32, 0));
        assert!(!signal_process_group(0, 0));
    }

    #[test]
    fn command_uses_pipes_and_working_directory() {
        let plan = SpawnPlan {
            program: OsString::from(if cfg!(windows) {
                "python.exe"
            } else {
                "python3"
            }),
            args: vec![OsString::from("--version")],
            current_dir: PathBuf::from("."),
            home: PathBuf::from("/tmp/learner-home"),
        };
        let command = build_command(&plan);
        assert_eq!(command.get_program(), plan.program);
        assert_eq!(
            command.get_args().collect::<Vec<_>>(),
            plan.args.iter().collect::<Vec<_>>()
        );
        assert_eq!(command.get_current_dir(), Some(plan.current_dir.as_path()));
        assert!(command.get_envs().any(|(key, value)| {
            key == OsStr::new("PYTHONUNBUFFERED") && value == Some(OsStr::new("1"))
        }));
        assert!(command.get_envs().any(|(key, value)| {
            key == OsStr::new("PYTHONDONTWRITEBYTECODE") && value == Some(OsStr::new("1"))
        }));
        assert!(command.get_envs().any(|(key, value)| {
            key == OsStr::new("DEEPTUTOR_HOME") && value == Some(plan.home.as_os_str())
        }));
        assert!(command.get_envs().any(|(key, value)| {
            key == OsStr::new("PYTHONIOENCODING") && value == Some(OsStr::new("utf-8:replace"))
        }));
    }

    #[test]
    fn spawn_plan_home_reaches_python_environment() {
        let home = PathBuf::from("/tmp/learner-composed-home");
        let runtime = RuntimeResolution {
            repository: PathBuf::from("/repo"),
            python: PathBuf::from("/repo/.venv/bin/python"),
            home: home.clone(),
            source: RuntimeSource::PackagedResources,
        };
        let plan = spawn_plan(&runtime, Path::new("/tmp/ready.json"));
        let command = build_command(&plan);

        assert!(command.get_envs().any(|(key, value)| {
            key == OsStr::new("DEEPTUTOR_HOME") && value == Some(home.as_os_str())
        }));
    }
}
