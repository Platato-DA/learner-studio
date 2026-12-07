"""Run release privacy regressions with the CI's pinned detect-secrets."""

from hashlib import sha1, sha256
import io
import json
import os
from pathlib import Path
from secrets import token_hex
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import quote
from zipfile import ZipFile

REPOSITORY = Path(__file__).resolve().parents[2]
SCANNER = REPOSITORY / "scripts/check_secret_changes.py"
LEDGER = "scripts/release-privacy-allowlist.json"
SOURCE_DIR = "learner-studio-fixture"
IDENTITY = "Synthetic Release <fixture@example.invalid>"


class ReleasePrivacyTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.environment = dict(
            os.environ,
            GIT_AUTHOR_NAME="Synthetic Release",
            GIT_COMMITTER_NAME="Synthetic Release",
            GIT_AUTHOR_EMAIL="fixture@example.invalid",
            GIT_COMMITTER_EMAIL="fixture@example.invalid",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        self.token = "gh" + "p_" + token_hex(18)
        self.aws_fixture = "AK" + "IA" + token_hex(8).upper()
        self.contact = "@".join(("fixture-private", "local-example.sandbox"))
        self.home_path = "/".join(("", "Users", "fixture-private-owner", "sample.txt"))
        self.baseline = json.loads((REPOSITORY / ".secrets.baseline").read_text())
        self.baseline["results"] = {}
        self.write(".secrets.baseline", self.baseline)
        self.approvals = {
            "commit_identity_sha256": sha256(IDENTITY.lower().encode()).hexdigest(),
            "identity": {},
        }
        self.write(LEDGER, self.approvals)
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false", *args],
            cwd=self.repo,
            env=self.environment,
            stderr=subprocess.DEVNULL,
        )

    def write(self, name, value):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    def commit(self, message="Synthetic release fixture"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").decode().strip()

    def scan(self, code, *args):
        result = subprocess.run(
            [sys.executable, str(SCANNER), *args],
            cwd=self.repo,
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        output = result.stdout + result.stderr
        for value in (self.token, self.aws_fixture, self.contact, "fixture-private-owner"):
            self.assertFalse(
                value in output, "Scanner output must not disclose a synthetic sensitive value."
            )
        self.assertEqual(result.returncode, code, output)
        return output

    def wheel(self, members, extra_source_dir=None):
        tree = self.git("rev-parse", "HEAD^{tree}").decode().strip()
        commit = self.git("rev-parse", "HEAD").decode().strip()
        source = self.git("archive", "--format=tar.gz", f"--prefix={SOURCE_DIR}/", "HEAD")
        if extra_source_dir:
            amended = io.BytesIO()
            with tarfile.open(fileobj=io.BytesIO(source), mode="r:gz") as original:
                with tarfile.open(fileobj=amended, mode="w:gz") as archive:
                    for member in original:
                        archive.addfile(
                            member, original.extractfile(member) if member.isfile() else None
                        )
                    member = tarfile.TarInfo(f"{SOURCE_DIR}/{extra_source_dir}")
                    member.type = tarfile.DIRTYPE
                    archive.addfile(member)
            source = amended.getvalue()
        path = self.repo / "candidate.whl"
        with ZipFile(path, "w") as archive:
            archive.writestr("deeptutor_web/corresponding-source.tar.gz", source)
            archive.writestr(
                "deeptutor_web/corresponding-source.json",
                json.dumps(
                    {
                        "commit": commit,
                        "tree": tree,
                        "version": "fixture",
                        "sha256": sha256(source).hexdigest(),
                    }
                ),
            )
            for name, data in members.items():
                archive.writestr(name, data)
        return path

    def test_only_the_root_source_example_is_allowed(self):
        self.write(".env.example", b"FIXTURE=true\n")
        self.commit()
        wheel = self.wheel({})
        self.scan(0, "--release", "--wheel", str(wheel))
        bad_wheel = self.wheel(
            {
                "pkg/private/.env_private/": b"",
                "pkg/private/.env_cache/config.txt": b"example",
                ".env.example": b"FIXTURE=true\n",
            },
            extra_source_dir=".env_source",
        )
        output = self.scan(1, "--release", "--wheel", str(bad_wheel))
        self.assertIn("wheel pkg/private/.env_private/", output)
        self.assertIn("wheel pkg/private/.env_cache/config.txt", output)
        self.assertIn("wheel .env.example", output)
        self.assertIn("source .env_source", output)
        bad_wheel.unlink()
        self.write(".env_private", b"FIXTURE=true\n")
        self.write("nested/.ENV.example/file.txt", b"example\n")
        self.commit()
        output = self.scan(1, "--release")
        self.assertIn("tracked .env_private", output)
        self.assertIn("tracked nested/.ENV.example/file.txt", output)

    def test_external_contribution_and_github_merge_pass_without_an_author_allowlist(self):
        self.commit()
        main = self.git("branch", "--show-current").decode().strip()
        self.git("switch", "-qc", "contribution")
        self.environment.update(GIT_AUTHOR_NAME="Contributor", GIT_COMMITTER_NAME="Contributor")
        noreply = "123+contributor" + "@users.noreply.github.com"
        self.environment.update(GIT_AUTHOR_EMAIL=noreply, GIT_COMMITTER_EMAIL=noreply)
        self.write("example.txt", b"Example contribution")
        self.commit("Add an example")
        self.git("switch", "-q", main)
        self.environment.update(
            GIT_AUTHOR_NAME="GitHub",
            GIT_COMMITTER_NAME="GitHub",
            GIT_AUTHOR_EMAIL="noreply@github.com",
            GIT_COMMITTER_EMAIL="noreply@github.com",
        )
        self.git(
            "merge",
            "--no-ff",
            "contribution",
            "-m",
            f"Merge example\n\nCo-authored-by: Contributor <{noreply}>",
        )
        self.scan(0, "--release")
        self.environment["GIT_AUTHOR_EMAIL"] = self.contact
        bad_commit = self.commit("Privacy regression")
        output = self.scan(1, "--release")
        self.assertIn(f"history {bad_commit}:1 (email address)", output)

    def test_retina_image_density_names_are_not_email_addresses(self):
        self.write("icons/128x128@2x.png", b"png fixture")
        self.write("icons/sources.json", {"asset": "128x128@2x.png"})
        self.commit()
        self.scan(0, "--release")

    def test_bomless_utf16_contents_and_generated_wheel_text(self):
        self.commit()
        payload = f"学习资料\nSource: {self.home_path}\n{self.token}\n"
        wheel = self.wheel(
            {"deeptutor_web/.next/static/chunks/sample.js": payload.encode("utf-16-be")}
        )
        output = self.scan(1, "--release", "--wheel", str(wheel))
        self.assertIn(
            "wheel deeptutor_web/.next/static/chunks/sample.js:2 (personal home path)", output
        )
        self.assertIn("wheel deeptutor_web/.next/static/chunks/sample.js:3 (GitHub Token)", output)
        wheel.unlink()
        for encoding in ("utf-16-le", "utf-16-be"):
            self.write(f"{encoding}.txt", payload.encode(encoding))
        self.commit()
        output = self.scan(1, "--release")
        for encoding in ("utf-16-le", "utf-16-be"):
            self.assertIn(f"tracked {encoding}.txt:2 (personal home path)", output)
            self.assertIn(f"tracked {encoding}.txt:3 (GitHub Token)", output)

    def test_reachable_commit_messages_and_paths_are_checked_and_redacted(self):
        self.commit()
        filenames = [
            f"docs/{self.contact}.txt",
            f"docs/{self.token}.txt",
            f"docs/{quote(self.home_path, safe='')}.txt",
        ]
        for name in filenames:
            self.write(name, b"synthetic contents only\n")
        bad_revision = self.commit(f"Fixture change\n\n{self.home_path}\n{self.token}\n")
        for name in filenames:
            (self.repo / name).unlink()
        self.commit("Remove synthetic bad paths")
        output = self.scan(1, "--release")
        self.assertIn(f"history {bad_revision}:3 (personal home path)", output)
        self.assertIn(f"history {bad_revision}:4 (GitHub Token)", output)
        for category in ("email address", "personal home path", "GitHub Token"):
            self.assertIn(f"history <sensitive path>:0 ({category})", output)

    def test_project_python_in_wheel_matches_the_corresponding_source(self):
        name = "deeptutor/lesson.py"
        source = b'lesson = "current"\n'
        self.write(name, source)
        self.commit()
        self.scan(0, "--release", "--wheel", str(self.wheel({name: source})))
        missing = self.scan(1, "--release", "--wheel", str(self.wheel({})))
        self.assertIn(f"wheel {name}:0 (Python module missing from wheel)", missing)
        extra = "deeptutor_cli/local_example.py"
        wheel = self.wheel({name: b'lesson = "previous"\n', extra: b"sample = 1\n"})
        output = self.scan(1, "--release", "--wheel", str(wheel))
        for key in (name, extra):
            self.assertIn(
                f"wheel {key}:0 (Python module differs from corresponding source)", output
            )

    def test_only_exact_opaque_fixtures_are_allowed(self):
        reviewed = b"%PDF-1.4\n% reviewed synthetic fixture bytes\n"
        name = "fixture.pdf"
        self.approvals["opaque_fixtures"] = {name: sha256(reviewed).hexdigest()}
        self.write(LEDGER, self.approvals)
        self.write(name, reviewed)
        self.commit()
        self.scan(0, "--release")
        inner = io.BytesIO()
        with ZipFile(inner, "w") as archive:
            archive.writestr("inner.txt", "fixture data")
        packed = self.wheel({"pkg/without-extension": inner.getvalue()})
        output = self.scan(1, "--release", "--wheel", str(packed))
        self.assertIn("wheel pkg/without-extension:0 (unreviewed archive or PDF)", output)
        packed.unlink()
        self.write(name, b"Changed registered fixture bytes")
        self.commit()
        output = self.scan(1, "--release")
        self.assertIn("tracked fixture.pdf:0 (unreviewed archive or PDF)", output)

    def test_unreviewed_baseline_entry_does_not_suppress_a_detector(self):
        name = "value.txt"
        self.write(name, self.aws_fixture.encode())
        row = {
            "filename": name,
            "type": "AWS Access Key",
            "hashed_secret": sha1(self.aws_fixture.encode()).hexdigest(),
            "line_number": 1,
            "is_verified": False,
        }
        self.baseline["results"][name] = [row]
        self.write(".secrets.baseline", self.baseline)
        self.commit()
        empty = self.git("hash-object", "-t", "tree", os.devnull).decode().strip()
        self.assertIn("value.txt:1 (AWS Access Key)", self.scan(1, "--release"))
        self.assertIn("value.txt:1 (AWS Access Key)", self.scan(1, empty))
        row["is_secret"] = False
        self.write(".secrets.baseline", self.baseline)
        self.commit("Record reviewed synthetic fixture baseline entry")
        self.scan(0, "--release")
        self.scan(0, empty)


if __name__ == "__main__":
    unittest.main()
