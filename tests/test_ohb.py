"""Tests for the ohb terminal shortcuts."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import h_index  # noqa: E402
import ohb  # noqa: E402


class OhbTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="hermes-ohb-test-")
        self.root = Path(self._tmp.name).resolve()
        self._destination = tempfile.TemporaryDirectory(prefix="hermes-ohb-dest-")
        self.destination = Path(self._destination.name).resolve()
        self.index_path = self.root / h_index.INDEX_FILENAME
        self.target_path = self.destination / h_index.INDEX_FILENAME

    def tearDown(self) -> None:
        h_index.clear_hidden(self.index_path)
        h_index.clear_hidden(self.target_path)
        self._destination.cleanup()
        self._tmp.cleanup()

    def run_ohb(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = ohb.main(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def ohb(self, *args: str) -> tuple[int, str, str]:
        return self.run_ohb("--root", str(self.root), *args)

    def run_h_index(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = h_index.main(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def init_index(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = h_index.main(["--root", str(self.root), "init"])
        self.assertEqual(code, 0, stderr.getvalue())

    def assert_ok(self, result: tuple[int, str, str]) -> tuple[str, str]:
        code, stdout, stderr = result
        self.assertEqual(code, 0, f"command failed:\n{stderr}")
        return stdout, stderr

    def assert_fails(self, result: tuple[int, str, str], text: str) -> None:
        code, _stdout, stderr = result
        self.assertEqual(code, 1, f"command unexpectedly succeeded:\n{stderr}")
        self.assertIn(text, stderr)

    def index_text(self) -> str:
        return self.index_path.read_text(encoding="utf-8")


class OpenTests(OhbTestCase):
    def test_open_prints_index_or_path(self) -> None:
        self.init_index()
        self.assert_ok(
            self.run_h_index("--root", str(self.root), "folder", "src")
        )

        stdout, _stderr = self.assert_ok(self.ohb("open"))
        self.assertIn("codes:", stdout)
        self.assertIn("/A = src/", stdout)
        self.assertIn(h_index.STATE_MARKER, stdout)

        stdout, _stderr = self.assert_ok(self.ohb("open", "--path"))
        self.assertEqual(stdout.strip(), str(self.index_path))

        stdout, _stderr = self.assert_ok(
            self.run_ohb("open", "--root", str(self.root), "--path")
        )
        self.assertEqual(stdout.strip(), str(self.index_path))

    def test_missing_index_is_reported(self) -> None:
        self.assert_fails(self.ohb("open"), "not found")
        self.assert_fails(self.ohb("move", str(self.destination)), "not found")
        self.assert_fails(self.ohb("delete", "--yes"), "not found")
        self.assert_fails(self.ohb("visibility", "visible"), "not found")


class MoveTests(OhbTestCase):
    def test_move_relocates_index_and_keeps_content(self) -> None:
        self.init_index()
        self.assert_ok(
            self.run_h_index("--root", str(self.root), "folder", "src")
        )
        self.assert_ok(
            self.run_h_index("--root", str(self.root), "file", "src/main.py")
        )
        before = self.index_text()
        hidden_before = h_index.is_hidden(self.index_path)

        nested = self.destination / "nested" / "project"
        (nested / "src").mkdir(parents=True)
        (nested / "src" / "main.py").touch()
        self.target_path = nested / h_index.INDEX_FILENAME
        stdout, _stderr = self.assert_ok(self.ohb("move", str(nested)))
        self.assertIn("Moved h_index.md to:", stdout)
        self.assertFalse(self.index_path.exists())
        self.assertEqual(self.target_path.parent, nested)
        self.assertTrue(self.target_path.is_file())
        self.assertEqual(
            self.target_path.read_text(encoding="utf-8"),
            before,
        )
        self.assertEqual(h_index.is_hidden(self.target_path), hidden_before)

        code, _stdout, _stderr = self.run_h_index(
            "--root", str(nested), "verify"
        )
        self.assertEqual(code, 0)
        stdout, _stderr = self.assert_ok(
            self.run_ohb("--root", str(nested), "open", "--path")
        )
        self.assertEqual(stdout.strip(), str(nested / h_index.INDEX_FILENAME))

    def test_move_rejects_project_descendants_and_existing_target(self) -> None:
        self.init_index()
        before = self.index_text()

        nested = self.root / "nested"
        self.assert_fails(self.ohb("move", str(nested)), "inside its own project")
        self.assertFalse(nested.exists())
        self.assertEqual(self.index_text(), before)

        self.target_path.write_text("do not overwrite\n", encoding="utf-8")
        self.assert_fails(self.ohb("move", str(self.destination)), "already contains")
        self.assertEqual(
            self.target_path.read_text(encoding="utf-8"), "do not overwrite\n"
        )
        self.assertEqual(self.index_text(), before)

        self.target_path.unlink()
        regular_file = self.destination / "not-a-directory.txt"
        regular_file.write_text("x\n", encoding="utf-8")
        self.assert_fails(self.ohb("move", str(regular_file)), "not a directory")
        self.assertTrue(self.index_path.exists())

    def test_move_preserves_visible_state(self) -> None:
        self.init_index()
        self.assert_ok(self.ohb("visibility", "visible"))
        self.assertFalse(h_index.is_hidden(self.index_path))

        self.assert_ok(self.ohb("move", str(self.destination)))
        self.assertFalse(h_index.is_hidden(self.target_path))

    def test_move_updates_git_exclusion(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        subprocess.run(
            ["git", "init", "-q", str(self.root)],
            check=True,
            capture_output=True,
            text=True,
        )
        self.init_index()
        old_exclude = self.root / ".git" / "info" / "exclude"
        self.assertIn("/h_index.md", old_exclude.read_text(encoding="utf-8"))

        subprocess.run(
            ["git", "init", "-q", str(self.destination)],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assert_ok(self.ohb("move", str(self.destination)))

        self.assertNotIn("/h_index.md", old_exclude.read_text(encoding="utf-8"))
        new_exclude = self.destination / ".git" / "info" / "exclude"
        self.assertIn("/h_index.md", new_exclude.read_text(encoding="utf-8"))
        ignored = subprocess.run(
            [
                "git",
                "-C",
                str(self.destination),
                "check-ignore",
                "-q",
                "--",
                h_index.INDEX_FILENAME,
            ],
            check=False,
        )
        self.assertEqual(ignored.returncode, 0)


class DeleteTests(OhbTestCase):
    def test_delete_requires_confirmation_without_yes(self) -> None:
        self.init_index()
        with mock.patch("sys.stdin", io.StringIO("")):
            self.assert_fails(self.ohb("delete"), "without confirmation")
        self.assertTrue(self.index_path.exists())

        class TTY(io.StringIO):
            def isatty(self) -> bool:
                return True

        with mock.patch("sys.stdin", TTY("n\n")):
            code, stdout, _stderr = self.ohb("delete")
        self.assertEqual(code, 1)
        self.assertIn("Aborted.", stdout)
        self.assertTrue(self.index_path.exists())

    def test_delete_removes_index_and_git_entries(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        subprocess.run(
            ["git", "init", "-q", str(self.root)],
            check=True,
            capture_output=True,
            text=True,
        )
        exclude = self.root / ".git" / "info" / "exclude"
        exclude.write_text("custom-entry\n", encoding="utf-8")
        self.init_index()
        text = exclude.read_text(encoding="utf-8")
        self.assertIn("custom-entry", text)
        self.assertIn("/h_index.md", text)
        self.assertIn("/.h_index.lock", text)
        self.assertIn("/.h_index.*.tmp", text)

        stdout, _stderr = self.assert_ok(self.ohb("delete", "--yes"))
        self.assertIn("Deleted:", stdout)
        self.assertFalse(self.index_path.exists())
        text = exclude.read_text(encoding="utf-8")
        self.assertIn("custom-entry", text)
        self.assertNotIn("/h_index.md", text)
        self.assertNotIn("/.h_index.lock", text)
        self.assertNotIn("/.h_index.*.tmp", text)


class VisibilityTests(OhbTestCase):
    def test_visibility_toggles_hidden_attribute(self) -> None:
        self.init_index()
        supported = os.name == "nt" or sys.platform == "darwin"
        self.assertEqual(h_index.is_hidden(self.index_path), supported)

        stdout, _stderr = self.assert_ok(self.ohb("visibility", "visible"))
        self.assertIn("Visibility: visible", stdout)
        self.assertFalse(h_index.is_hidden(self.index_path))

        stdout, _stderr = self.assert_ok(self.ohb("visibility", "invisible"))
        if supported:
            self.assertIn("Visibility: invisible", stdout)
            self.assertTrue(h_index.is_hidden(self.index_path))
        else:
            self.assertIn("unsupported", stdout)
            self.assertFalse(h_index.is_hidden(self.index_path))

    def test_visibility_does_not_change_git_exclude(self) -> None:
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        subprocess.run(
            ["git", "init", "-q", str(self.root)],
            check=True,
            capture_output=True,
            text=True,
        )
        self.init_index()
        exclude = self.root / ".git" / "info" / "exclude"
        before = exclude.read_text(encoding="utf-8")
        self.assert_ok(self.ohb("visibility", "visible"))
        self.assertEqual(exclude.read_text(encoding="utf-8"), before)
        self.assert_ok(self.ohb("visibility", "invisible"))
        self.assertEqual(exclude.read_text(encoding="utf-8"), before)


class LauncherTests(unittest.TestCase):
    def test_launcher_reports_version(self) -> None:
        if os.name == "nt":
            command = ["cmd", "/c", str(REPO_ROOT / "bin" / "ohb.cmd"), "--version"]
        else:
            command = ["sh", str(REPO_ROOT / "bin" / "ohb"), "--version"]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"ohb {ohb.VERSION}")


if __name__ == "__main__":
    unittest.main()
