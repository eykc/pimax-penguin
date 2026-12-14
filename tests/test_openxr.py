import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]

# Stands in for monado-service: listen on the runtime's socket until asked to stop.
SERVICE = """#!{python}
import os, signal, socket, sys
runtime = os.environ["XDG_RUNTIME_DIR"]
listener = socket.socket(socket.AF_UNIX)
listener.bind(runtime + "/monado_comp_ipc")
signal.signal(signal.SIGTERM, lambda *_: (open(runtime + "/stopped", "w").write(os.environ["XRT_NO_STDIN"]), sys.exit(0)))
signal.pause()
"""


class ServiceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name)
        service = self.runtime / "monado-service"
        service.write_text(SERVICE.format(python=sys.executable))
        service.chmod(0o755)
        self.launcher = self.runtime / "pimax-openxr"
        script = (ROOT / "runtime/pimax-openxr").read_text()
        for name, value in {"python": sys.executable, "service": service, "serviceManifest": "service.json",
                            "manifest": "in-process.json", "tracker": "tracker.so"}.items():
            script = script.replace(f"@{name}@", str(value))
        self.launcher.write_text(script)
        self.launcher.chmod(0o755)
        self.env = {**os.environ, "PYTHONPATH": str(ROOT / "bin"), "PIMAX_GPU": "nvidia",
                    "XDG_RUNTIME_DIR": str(self.runtime)}
        self.app = ["sh", "-c", 'test -S "$XDG_RUNTIME_DIR/monado_comp_ipc" && echo "$XR_RUNTIME_JSON" && exit 7']

    def test_the_app_starts_once_the_runtime_listens_and_the_runtime_stops_after_it(self):
        # A socket nobody listens on, as a crashed runtime leaves it.
        stale = socket.socket(socket.AF_UNIX)
        stale.bind(str(self.runtime / "monado_comp_ipc"))
        stale.close()
        result = subprocess.run([self.launcher, "--service", "--", *self.app], env=self.env,
                                capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (7, "service.json\n"))
        self.assertEqual((self.runtime / "stopped").read_text(), "1")

    def test_a_runtime_that_fails_to_start_is_reported(self):
        (self.runtime / "monado-service").write_text("#!/bin/sh\nexit 1\n")
        result = subprocess.run([self.launcher, "--service", "--", *self.app], env=self.env,
                                capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (126, ""))
        self.assertIn("the headset runtime did not start", result.stderr)

    def test_shared_runtime_keeps_the_gpu_specific_x11_path(self):
        env = dict(self.env, DISPLAY=":1", XDG_SESSION_TYPE="x11")
        env.pop("XRT_COMPOSITOR_FORCE_RANDR", None)
        for gpu, randr in [("amd", "1"), ("nvidia", "unset")]:
            with self.subTest(gpu=gpu):
                app = ["sh", "-c", 'echo "$PIMAX_GPU ${XRT_COMPOSITOR_FORCE_RANDR-unset} $XR_RUNTIME_JSON"']
                result = subprocess.run([self.launcher, "--gpu", gpu, "--service", "--", *app],
                                        env=env, capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout, f"{gpu} {randr} service.json\n")

    def test_without_the_service_the_app_loads_the_runtime_itself(self):
        result = subprocess.run([self.launcher, "--", "sh", "-c", 'echo "$XR_RUNTIME_JSON"'], env=self.env,
                                capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (0, "in-process.json\n"))
        self.assertFalse((self.runtime / "monado_comp_ipc").exists())
