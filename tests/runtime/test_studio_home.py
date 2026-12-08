import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from deeptutor.runtime import home


def test_source_home_and_explicit_overrides(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(home.DEEPTUTOR_HOME_ENV, raising=False)
    assert home.get_runtime_home() == tmp_path

    monkeypatch.setenv(home.DEEPTUTOR_HOME_ENV, str(tmp_path / "environment"))
    assert home.get_runtime_home() == tmp_path / "environment"
    assert home.get_runtime_home(tmp_path / "explicit") == tmp_path / "explicit"


def test_distribution_must_own_the_imported_module(monkeypatch, tmp_path):
    monkeypatch.setattr(home, "PACKAGE_ROOT", tmp_path)
    installed_module = Path(home.__file__)
    monkeypatch.setattr(
        home.metadata,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _path: installed_module),
    )
    assert home.installed_studio_wheel()

    installed_module = tmp_path / "something-else" / "home.py"
    assert not home.installed_studio_wheel()
    installed_module = Path(home.__file__)
    (tmp_path / "pyproject.toml").touch()
    assert not home.installed_studio_wheel()


@pytest.mark.parametrize(
    ("platform", "relative"),
    [
        ("darwin", "Library/Application Support/Learner Studio"),
        ("linux", ".local/share/learner-studio"),
        ("win32", "AppData/Roaming/Learner Studio"),
    ],
)
def test_installed_app_has_its_own_platform_data_home(monkeypatch, tmp_path, platform, relative):
    monkeypatch.setattr(home, "installed_studio_wheel", lambda: True)
    monkeypatch.setattr(home.sys, "platform", platform)
    monkeypatch.setattr(home.Path, "home", lambda: tmp_path)
    for name in (home.DEEPTUTOR_HOME_ENV, "XDG_DATA_HOME", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)

    assert home.get_runtime_home() == tmp_path / relative
    assert home.get_runtime_data_root() == tmp_path / relative / "data"


def test_windows_installed_app_honors_appdata_data_home(monkeypatch, tmp_path):
    monkeypatch.setattr(home, "installed_studio_wheel", lambda: True)
    monkeypatch.setattr(home.sys, "platform", "win32")
    monkeypatch.setattr(home.Path, "home", lambda: tmp_path / "profile")
    roaming = tmp_path / "roaming-app-data"
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.delenv(home.DEEPTUTOR_HOME_ENV, raising=False)

    assert home.get_runtime_home() == roaming / "Learner Studio"
    assert home.get_runtime_data_root() == roaming / "Learner Studio" / "data"


def test_installed_wheel_defaults_selected_reading(monkeypatch):
    from deeptutor.runtime import launcher

    monkeypatch.delenv("DEEPTUTOR_SELECTED_READING", raising=False)
    monkeypatch.setattr(launcher, "installed_studio_wheel", lambda: True)
    launcher._default_selected_reading_for_studio_wheel()
    assert os.environ["DEEPTUTOR_SELECTED_READING"] == "1"


def test_installed_wheel_respects_explicit_selected_reading(monkeypatch):
    from deeptutor.runtime import launcher

    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "0")
    monkeypatch.setattr(launcher, "installed_studio_wheel", lambda: True)
    launcher._default_selected_reading_for_studio_wheel()
    assert os.environ["DEEPTUTOR_SELECTED_READING"] == "0"


def test_source_runs_do_not_default_selected_reading(monkeypatch):
    from deeptutor.runtime import launcher

    monkeypatch.delenv("DEEPTUTOR_SELECTED_READING", raising=False)
    monkeypatch.setattr(launcher, "installed_studio_wheel", lambda: False)
    launcher._default_selected_reading_for_studio_wheel()
    assert "DEEPTUTOR_SELECTED_READING" not in os.environ
