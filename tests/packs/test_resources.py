import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil

import pytest

from deeptutor.packs.__main__ import main
from deeptutor.services.reasoning_labs import pack
from deeptutor.services.reasoning_labs.contracts import PackError

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "packs"

# Pin the reviewed revisions independently of the production registry.
REVIEWED = {
    "bayes.screening": "047105495a6e9f7cd049eb4603a8e82751b894ded2d2684f33696b271397bec9",  # pragma: allowlist secret
    "berkson.filter": "41a831b97f72ba6e336de81e29a3e8546603aba02b20075ee6135bfd404b8f29",  # pragma: allowlist secret
    "books.blue": "387a1dc190e5c4b3fb7987f3031d593422c00ee0f241a6773fc9ce6f85de3a44",  # pragma: allowlist secret
    "braess.shortcut": "8e800e08ea0a3420f0e71a4980202ff6d68441e7114beb9088079aabaa468d1b",  # pragma: allowlist secret
    "ergodic.gamble": "6a19a5c0894ae8fbd082daf73aba8499692d9f8a61cbc8df4f68560211d3813e",  # pragma: allowlist secret
    "float.cancel": "59da0a9ce70a1d0a610151d8a621fcda44862af53e6049e33ac922460580171e",  # pragma: allowlist secret
    "hash.birthday": "2dc6184b4216e547ea2e5694fb9c5de99d5ff52628592ec56e51b071c35fa785",  # pragma: allowlist secret
    "highdim.shell": "c6add6dbefe77a11989dadb92e8094c68aaba3a99befdf8864c967d6866041b2",  # pragma: allowlist secret
    "law.overdetermination": "8c7d29aaf30c6eb17e3a429acc0698e1769a3d4f86fe203e494d2ac1a0da9918",  # pragma: allowlist secret
    "logic.badge": "a0a1e0c9580b67925e440d271fbee39e65f57ebbedbf7d25a3f1cc8dba73438e",  # pragma: allowlist secret
    "ride.home": "7512a697d284a8e2b9d7a0936b5e61a18bb65275a02f7e2a2ac227d977c125d2",  # pragma: allowlist secret
    "series.rearrangement": "0f7fa6063641083d15153922e19a832fff79e5573c43fc5cfb2766af3af20a83",  # pragma: allowlist secret
    "simpson.clinic": "4cac6d783aa87950faf96ad5146803685275d105b3801d13bba7c42a5c54ed01",  # pragma: allowlist secret
}


def test_source_and_identity_are_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "packs").mkdir()
    assert pack.resource_root() == SOURCE
    assert pack.list_builtin_packs() == tuple((name, 1) for name in REVIEWED)
    assert pack.RESOURCE_NAMES == (
        "study-pack.v1.schema.json",
        *(f"examples/{name}.json" for name in REVIEWED),
    )
    assert len(pack.RESOURCE_NAMES) == 14
    for name, rev in pack.list_builtin_packs():
        case = pack.load_builtin_pack(name, rev)
        data = json.loads((SOURCE / "examples" / f"{name}.json").read_bytes())
        canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        assert hashlib.sha256(canonical.encode()).hexdigest() == case.digest == REVIEWED[name]
    for name, rev in (("../ride.home", 1), ("ride.home", 2), ("ride.home", True)):
        with pytest.raises(PackError, match="E_PROFILE"):
            pack.load_builtin_pack(name, rev)


def test_unicode_and_key_order_for_canonical_digest():
    data = json.loads((SOURCE / "examples/ride.home.json").read_bytes())
    data.update(title="骑到家了吗？", locale="zh-CN")
    digest = pack.check_pack(json.dumps(data, indent=4)).case.digest
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert (
        pack.check_pack(canonical).case.digest
        == digest
        == hashlib.sha256(canonical.encode()).hexdigest()
    )
    data["title"] = "还要多久？"
    assert pack.check_pack(json.dumps(data)).case.digest != digest


def test_installed_resources_no_cwd_fallback(tmp_path, monkeypatch, capsys):
    # Use a real importlib.resources package outside the checkout.
    lib = tmp_path / "study_resources"
    target = lib / "builtin_packs"
    (target / "examples").mkdir(parents=True)
    (lib / "__init__.py").touch()
    for file in SOURCE.rglob("*.json"):
        shutil.copyfile(file, target / file.relative_to(SOURCE))
    (tmp_path / "pyproject.toml").touch()
    shutil.copytree(SOURCE, tmp_path / "packs")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(pack, "_PROJECT", tmp_path)
    monkeypatch.setattr(pack, "__package__", "study_resources")
    assert pack.resource_root() == target
    assert main(["check"]) == 0
    assert "13/13 PASS source=builtin_packs" in capsys.readouterr().out
    ride = target / "examples/ride.home.json"
    ride.write_bytes(ride.read_bytes().replace(b"Still 20?", b"Something else?"))
    with pytest.raises(PackError, match="E_SCHEMA /rev"):
        pack.load_builtin_pack("ride.home", 1)
    ride.unlink()
    assert main(["check"]) == 2
    assert "12/13 PASS" in capsys.readouterr().out
    (target / "study-pack.v1.schema.json").unlink()
    assert main(["check", str(SOURCE / "examples/ride.home.json")]) == 2


def test_builtin_rejects_linked_root(tmp_path, monkeypatch):
    alias = tmp_path / "builtin_packs"
    alias.symlink_to(SOURCE, target_is_directory=True)
    monkeypatch.setattr(pack, "resource_root", lambda: alias)
    assert main(["check"]) == 2


@pytest.fixture
def build_packs(tmp_path, monkeypatch):
    import setuptools

    # Exercise the real staging hook without building the unrelated application.
    monkeypatch.setattr(setuptools, "setup", lambda **kwargs: None)
    command = runpy.run_path(str(ROOT / "setup.py"))["LearnerStudioBuildPy"]
    monkeypatch.setitem(command.run.__globals__, "PROJECT_ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)

    def run():
        distribution = setuptools.Distribution({"packages": [], "py_modules": []})
        distribution.script_name = "setup.py"
        build = command(distribution)
        build.build_lib = str(tmp_path / "lib")
        build.ensure_finalized()
        build.run()

    return run


def test_incremental_build_rewrites_older_sources(tmp_path, build_packs):
    source = tmp_path / "packs"
    shutil.copytree(SOURCE, source)
    target = tmp_path / "lib/deeptutor/services/reasoning_labs/builtin_packs"
    build_packs()
    (target / "examples/stale.json").touch()
    for path in source.rglob("*.json"):
        path.write_bytes(path.read_bytes() + b"\n")
        os.utime(path, (1, 1))
    build_packs()
    assert {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()} == {
        p.relative_to(source): p.read_bytes() for p in source.rglob("*.json")
    }


def test_build_rejects_linked_source(tmp_path, build_packs):
    (tmp_path / "packs").symlink_to(SOURCE, target_is_directory=True)
    with pytest.raises(OSError, match="symbolic"):
        build_packs()


def test_installed_package_never_uses_adjacent_source(tmp_path, monkeypatch):
    package = tmp_path / "deeptutor/services/reasoning_labs"
    package.mkdir(parents=True)
    for name in ("pyproject.toml", "setup.py"):
        (tmp_path / name).touch()
    shutil.copytree(SOURCE, tmp_path / "packs")
    monkeypatch.setattr(pack, "_PROJECT", tmp_path)
    monkeypatch.setattr(pack.resources, "files", lambda _: package)
    target = package / "builtin_packs"
    target.mkdir()
    assert pack.resource_root() == target
    assert main(["check"]) == 2
    target.rmdir()
    (tmp_path / "learner_studio-1.0.dist-info").mkdir()
    assert pack.resource_root() == target
    assert main(["check"]) == 2


def test_build_rejects_linked_destination(tmp_path, build_packs):
    shutil.copytree(SOURCE, tmp_path / "packs")
    external = tmp_path / "external"
    external.mkdir()
    (tmp_path / "lib").symlink_to(external, target_is_directory=True)
    with pytest.raises(OSError, match="symbolic"):
        build_packs()
    assert not list(external.iterdir())
