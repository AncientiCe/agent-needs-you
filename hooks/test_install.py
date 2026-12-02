"""Regression coverage for launching the installed relay in Codex's shell."""

import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import install


class HookCommandTests(unittest.TestCase):
    def test_posix_command_preserves_arguments(self):
        with patch.object(install.sys, "platform", "linux"), \
                patch.object(install, "python_path", return_value="/opt/Python Tools/python"):
            command = install.hook_command(Path("/tmp/my home/relay.py"), "codex", "http://127.0.0.1/hook")
        self.assertEqual(shlex.split(command), [
            "/opt/Python Tools/python", "-S", "/tmp/my home/relay.py",
            "--agent", "codex", "--url", "http://127.0.0.1/hook",
        ])

    def test_other_windows_agents_keep_their_command(self):
        with patch.object(install.sys, "platform", "win32"), \
                patch.object(install, "python_path", return_value="C:/Python/python.exe"):
            for agent in ("claude", "cursor"):
                command = install.hook_command(Path("relay.py"), agent, "http://127.0.0.1/hook")
                self.assertTrue(command.startswith('"C:/Python/python.exe" -S '))
            command = install.hook_command(Path("relay.py"), "codex", "http://127.0.0.1/hook", "cmd")
            self.assertTrue(command.startswith('"C:/Python/python.exe" -S '))

    @unittest.skipUnless(sys.platform == "win32", "requires Windows PowerShell")
    def test_powershell_launches_relay_with_literal_paths_and_stdin(self):
        with tempfile.TemporaryDirectory(prefix="relay $' ") as folder:
            relay = Path(folder) / ".claude-light" / "relay.py"
            relay.parent.mkdir()
            relay.write_text(
                "import json,sys\n"
                "print(json.dumps({'args':sys.argv[1:],'input':json.load(sys.stdin)}))\n",
                encoding="utf-8",
            )
            url = "http://127.0.0.1/hook?token=$literal'quote"
            command = install.hook_command(relay, "codex", url)
            payload = {"hook_event_name": "PostToolUse", "session_id": "regression-test"}
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                input=json.dumps(payload), capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {
                "args": ["--agent", "codex", "--url", url], "input": payload,
            })


class UninstallTests(unittest.TestCase):
    def run_install(self, home, *args):
        argv = ["install.py", "--home", str(home), *args]
        with patch.object(install.sys, "argv", argv), patch("builtins.print"):
            install.main()

    def test_partial_uninstall_keeps_relay_for_other_agents(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            relay = home / ".claude-light" / "relay.py"
            self.run_install(home, "--agents", "claude,cursor,codex", "--ip", "127.0.0.1")
            self.run_install(home, "--agents", "claude", "--uninstall")
            self.assertTrue(relay.exists())
            self.assertNotIn("relay.py", (home / ".claude" / "settings.json").read_text())
            self.run_install(home, "--agents", "cursor,codex", "--uninstall")
            self.assertFalse(relay.exists())

    def test_full_uninstall_removes_relay(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            self.run_install(home, "--agents", "claude,cursor,codex", "--ip", "127.0.0.1")
            self.run_install(home, "--agents", "claude,cursor,codex", "--uninstall")
            self.assertFalse((home / ".claude-light" / "relay.py").exists())


def cursor_parse(text):
    """Cursor's hooks.json loader: drops everything from // to end of line, strings included."""
    return json.loads(re.sub(r"//.*$", "", text, flags=re.M))


class CursorHooksTests(unittest.TestCase):
    def run_install(self, home, *args):
        argv = ["install.py", "--home", str(home), *args]
        with patch.object(install.sys, "argv", argv), patch("builtins.print"):
            install.main()

    def test_cursor_reads_the_board_urls(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            self.run_install(home, "--agents", "cursor", "--ip", "127.0.0.1,127.0.0.2")
            text = (home / ".cursor" / "hooks.json").read_text(encoding="utf-8")
            self.assertNotIn("//", text)
            doc = cursor_parse(text)
            self.assertEqual(doc, json.loads(text))
            command = doc["hooks"]["stop"][0]["command"]
            self.assertIn("--url http://127.0.0.1/hook,http://127.0.0.2/hook", command)

    def test_rerun_repairs_a_file_written_with_plain_slashes(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            self.run_install(home, "--agents", "cursor", "--ip", "127.0.0.1")
            path = home / ".cursor" / "hooks.json"
            path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=2),
                            encoding="utf-8")  # as older installers wrote it
            self.assertIn("//", path.read_text(encoding="utf-8"))
            self.run_install(home, "--agents", "cursor", "--ip", "127.0.0.1")
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("//", text)
            self.assertEqual(cursor_parse(text), json.loads(text))

    def test_other_agents_keep_plain_slashes(self):
        with tempfile.TemporaryDirectory() as home:
            home = Path(home)
            self.run_install(home, "--agents", "claude", "--ip", "127.0.0.1")
            self.assertIn("http://127.0.0.1/hook", (home / ".claude" / "settings.json").read_text())


if __name__ == "__main__":
    unittest.main()
