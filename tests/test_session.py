import os
from pathlib import Path
import shutil
import subprocess
import sys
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
            f"#!{sys.executable}\n"
            "import os, sys\n"
            "print('node_reuse_disabled=' + os.environ.get('MSBUILDDISABLENODEREUSE', '0'))\n"
            "print('ue_arguments=' + os.environ.get('UE-CmdLineArgs', ''))\n"
            "print(*sys.argv[1:], sep='\\n')\n"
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
        self.env.pop("UE-CmdLineArgs", None)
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

    def test_generic_launcher_preserves_editor_wrapper_and_native_commands(self):
        for app in [
            ["ue", "."],
            ["/run/current-system/sw/bin/ue", "project with spaces", "-log"],
            ["/path/to/UnrealEditor"],
            ["ue"],
            ["./tools/editor", "--tracking", "-Example=two words"],
            ["./Other Game", "two words"],
            ["./Linux/unrelated.sh"],
        ]:
            with self.subTest(app=app):
                cmd = subprocess.check_output([self.generic, *app], cwd=self.build,
                                              env=self.env, text=True).splitlines()
                self.assertFalse(any("RuntimeMaxSec=" in arg for arg in cmd))
                self.assertIn("ue_arguments=-openxrpiekeepinstance", cmd)
                expected = ["--service", "--", str(ROOT / "bin/pimax-audio"), *app]
                self.assertEqual(cmd[-len(expected):], expected)

    def test_editor_environment_preserves_existing_arguments_through_wrappers(self):
        existing = '-log -Example="two words"'
        for session_type in ("x11", "wayland"):
            with self.subTest(session_type=session_type):
                cmd = subprocess.check_output(
                    [self.generic, "./tools/editor"], cwd=self.build,
                    env=self.env | {"XDG_SESSION_TYPE": session_type, "UE-CmdLineArgs": existing},
                    text=True).splitlines()
                self.assertIn(f"ue_arguments={existing} -openxrpiekeepinstance", cmd)
                self.assertEqual(cmd[-1], "./tools/editor")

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

    def test_x11_session_releases_msbuild_workers_through_any_wrapper(self):
        for session_type, disabled in (("x11", 1), ("wayland", 0)):
            for app in (["ue", "."], ["/path/to/UnrealEditor"], ["./tools/editor"],
                        ["./Linux/SampleGame.sh"], ["./Other Game"]):
                with self.subTest(session_type=session_type, app=app):
                    cmd = subprocess.check_output([self.generic, *app], cwd=self.build,
                                                  env=self.env | {"XDG_SESSION_TYPE": session_type}, text=True)
                    self.assertEqual(cmd.splitlines()[0], f"node_reuse_disabled={disabled}")

    def test_conflicting_deadlines_are_rejected(self):
        cmd = [ROOT / "bin/pimax-session", "--seconds", "45", "--until-exit", "true"]
        result = subprocess.run(cmd, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, 2)
