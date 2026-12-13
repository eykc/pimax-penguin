import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.build = Path(temp.name) / "Packaged build"
        game_dir = self.build / "Linux"
        (game_dir / "SampleGame/Binaries/Linux").mkdir(parents=True)
        self.game = game_dir / "SampleGame.sh"
        self.game.touch()
        self.game.chmod(0o755)
        # Inspect systemd's arguments before any hardware or FHS process is started.
        fake_bin = Path(temp.name)
        manager = fake_bin / "systemd-run"
        manager.write_text(
            "#!/bin/sh\n"
            "printf 'node_reuse_disabled=%s\\n' \"${MSBUILDDISABLENODEREUSE:-0}\"\n"
            "printf '%s\\n' \"$@\"\n"
        )
        manager.chmod(0o755)
        self.stopped = fake_bin / "stopped"
        control = fake_bin / "systemctl"
        control.write_text(f"#!/bin/sh\necho \"$@\" > {self.stopped}\n")
        control.chmod(0o755)
        steam = fake_bin / "steam-run"
        steam.write_text("#!/bin/sh\nexit 0\n")
        steam.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}", "XDG_SESSION_TYPE": "x11"}
        self.env.pop("MSBUILDDISABLENODEREUSE", None)
        self.generic = fake_bin / "out/runtime/bin/pimax-run"
        self.generic.parent.mkdir(parents=True)
        script = (ROOT / "runtime/pimax-run.sh").read_text()
        self.generic.write_text(script.replace("@tools@", str(ROOT)).replace("@bash@", shutil.which("bash")))
        self.generic.chmod(0o755)

    def test_default_and_explicit_timeout_reach_systemd(self):
        for command, seconds in [([ROOT / "bin/pimax-session"], 45),
                                 ([self.generic, "--seconds", "120"], 120)]:
            with self.subTest(seconds=seconds):
                cmd = subprocess.check_output([*command, "--", "true"], env=self.env, text=True).splitlines()
                self.assertIn("--unit=pimax-session", cmd)
                self.assertIn(f"--property=RuntimeMaxSec={seconds - 2}s", cmd)
                self.assertIn("--property=TimeoutStopSec=2s", cmd)

    def test_whatever_the_app_leaves_behind_is_stopped_when_it_exits(self):
        subprocess.check_call([ROOT / "bin/pimax-session", "--", "true"], env=self.env, stdout=subprocess.DEVNULL)
        self.assertEqual(self.stopped.read_text(), "--user stop pimax-session.scope\n")

    def test_options_in_either_order_reach_the_session_and_the_audio_helper(self):
        for options in (["--audio", "bt", "--seconds", "50"], ["--seconds", "50", "--audio", "bt"]):
            cmd = subprocess.check_output([self.generic, *options, "true"], env=self.env, text=True).splitlines()
            self.assertIn("--property=RuntimeMaxSec=48s", cmd)
            self.assertEqual(cmd[-4:], [str(ROOT / "bin/pimax-audio"), "--output", "bt", "true"])

    def test_generic_launcher_keeps_the_editor_and_native_apps_until_exit(self):
        for app, flags in [
            (["ue", "."], ["-openxrpiekeepinstance"]),
            (["/run/current-system/sw/bin/ue", "project with spaces", "-log"], ["-openxrpiekeepinstance"]),
            (["/path/to/UnrealEditor"], ["-openxrpiekeepinstance"]),
            (["ue"], []),
            (["./Other Game", "two words"], []),
            (["./Linux/unrelated.sh"], []),
        ]:
            cmd = subprocess.check_output([self.generic, *app], cwd=self.build, env=self.env, text=True).splitlines()
            self.assertFalse(any("RuntimeMaxSec=" in arg for arg in cmd))
            expected = ["--service", "--", str(ROOT / "bin/pimax-audio"), *app, *flags]
            self.assertEqual(cmd[-len(expected):], expected)

    def test_generic_launcher_adapts_the_packaged_game(self):
        option = "-Example=two words"
        cmd = subprocess.check_output([self.generic, "./Linux/SampleGame.sh", option],
                                      cwd=self.build, env=self.env, text=True).splitlines()
        self.assertFalse(any("RuntimeMaxSec=" in arg for arg in cmd))
        self.assertIn("--unit=pimax-session", cmd)
        expected = [str(ROOT / "bin/pimax-audio"), "steam-run", str(self.game), "-vr", "-vulkan", option]
        self.assertEqual(cmd[-len(expected):], expected)

    def test_missing_packaged_build_exits_before_starting_the_session(self):
        self.game.unlink()
        result = subprocess.run([self.generic, "./Linux/SampleGame.sh"], cwd=self.build,
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("expected an executable", result.stderr)

    def test_x11_editor_releases_msbuild_workers(self):
        for session_type, app, disabled in [
            ("x11", ["ue", "."], 1),
            ("x11", ["/path/to/UnrealEditor"], 1),
            ("x11", ["./Linux/SampleGame.sh"], 0),
            ("wayland", ["ue", "."], 0),
        ]:
            with self.subTest(session_type=session_type, app=app):
                cmd = subprocess.check_output([self.generic, *app], cwd=self.build,
                                              env=self.env | {"XDG_SESSION_TYPE": session_type}, text=True)
                self.assertEqual(cmd.splitlines()[0], f"node_reuse_disabled={disabled}")

    def test_conflicting_deadlines_are_rejected(self):
        cmd = [ROOT / "bin/pimax-session", "--seconds", "45", "--until-exit", "true"]
        result = subprocess.run(cmd, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, 2)
