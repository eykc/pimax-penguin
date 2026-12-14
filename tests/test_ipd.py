import contextlib
import fcntl
from importlib.machinery import SourceFileLoader
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "bin/pimax-ipd"
sys.path.insert(0, str(SCRIPT.parent))
from pimax_usb import eye_usb_access

loader = SourceFileLoader("pimax_ipd", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
ipd = importlib.util.module_from_spec(spec)
loader.exec_module(ipd)


class IpdTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.runtime = Path(self.scratch.name)
        self.state = self.runtime / "pimax-p3c"
        self.state.mkdir(mode=0o700)
        self.settings = self.state / "settings.json"
        self.now = 1000.0
        self.next_snapshot = None
        self.data = {
            "version": 1, "model": "DreamAir", "serial": "fixture",
            "runtime_started_unix_ms": 100, "ipd_mm": 63.0, "eye_tracking": {"enabled": True},
            "auto_ipd": {"at": 0, "state": "idle", "target_ipd_mm": None},
        }
        self.publish()
        self.env = {"XDG_RUNTIME_DIR": str(self.runtime)}
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, self.env, clear=True))
        self.stack.enter_context(patch.object(ipd.time, "time_ns", side_effect=lambda: int(self.now * 1e9)))
        self.stack.enter_context(patch.object(ipd.time, "monotonic", side_effect=lambda: self.now))
        self.stack.enter_context(patch.object(ipd.time, "sleep", side_effect=self.tick))
        self.stack.enter_context(patch.object(sys, "argv", ["pimax-ipd"]))
        self.usb = self.stack.enter_context(patch.object(ipd, "eye_usb_access", return_value="ready"))
        self.notice = self.runtime / "pimax-ipd-notice"
        self.notice.touch()
        self.stack.enter_context(patch.object(ipd, "__file__", str(self.runtime / "pimax-ipd")))
        self.socket_check = self.stack.enter_context(patch.object(Path, "is_socket", return_value=True))
        self.spawn = self.stack.enter_context(patch.object(ipd.subprocess, "run"))
        self.stdout = self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.stderr = self.stack.enter_context(contextlib.redirect_stderr(io.StringIO()))

    def publish(self):
        self.data["updated_unix_ms"] = int(self.now * 1000)
        (self.state / "status.json").write_text(json.dumps(self.data))

    def tick(self, seconds):
        self.now += seconds
        if self.next_snapshot and self.settings.exists():
            values = json.loads(self.settings.read_text())
            if ipd.TRIGGER in values:
                self.next_snapshot(int(values[ipd.TRIGGER]))
        self.publish()

    def report(self, at, *, state="done", target=65.5, actual=65.5):
        self.data["ipd_mm"] = actual
        self.data["auto_ipd"] = {
            "at": at, "state": state, "target_ipd_mm": target,
            "message": "Could not detect both eyes" if state == "failed" else None,
        }

    def test_command_matches_request_and_waits_for_physical_lenses(self):
        self.settings.write_text(json.dumps({"PIMAX_BRIGHTNESS": "50", "PIMAX_IPD_MM": None}))
        replies = ["other request", "target only", "verified"]

        def respond(at):
            stage = replies.pop(0)
            if stage == "other request":
                self.report(at - 1)
            elif stage == "target only":
                self.report(at, actual=63)
            else:
                self.report(at, actual=65.49)

        self.next_snapshot = respond
        ipd.main()
        self.assertEqual(replies, [])
        self.assertIn("65.49 mm", self.stdout.getvalue())
        values = json.loads(self.settings.read_text())
        self.assertEqual(values["PIMAX_BRIGHTNESS"], "50")
        self.assertIsNone(values["PIMAX_IPD_MM"])
        self.assertIsInstance(values[ipd.TRIGGER], str)
        self.assertEqual(stat.S_IMODE(self.settings.stat().st_mode), 0o600)
        self.spawn.assert_called_once_with([self.notice, "65.49"], check=True, timeout=7, capture_output=True)

    def test_driver_failure_leaves_notice_unsent(self):
        self.next_snapshot = lambda at: self.report(at, state="failed")
        with self.assertRaisesRegex(ipd.IpdError, "both eyes"):
            ipd.main()
        self.spawn.assert_not_called()
        self.usb.assert_not_called()

    def test_waiting_and_denied_leaves_settings_untouched(self):
        self.data["eye_tracking"]["state"] = "waiting for EyeChip"
        self.publish()
        self.settings.write_text('{"PIMAX_BRIGHTNESS":"50"}')
        self.usb.return_value = "needs access"
        with self.assertRaisesRegex(ipd.IpdError, "lacks read/write access"):
            ipd.main()
        self.assertEqual(self.settings.read_text(), '{"PIMAX_BRIGHTNESS":"50"}')
        self.spawn.assert_not_called()

    def test_idle_tracker_with_denied_usb_does_not_start_a_measurement(self):
        self.data["eye_tracking"]["state"] = "idle"
        self.publish()
        self.usb.return_value = "needs access"
        with self.assertRaisesRegex(ipd.IpdError, "EyeChip is idle.*lacks read/write"):
            ipd.main()
        self.assertFalse(self.settings.exists())

    def test_eye_sample_failure_reports_what_is_waiting_at_failure(self):
        def fail(at):
            self.data["eye_tracking"]["state"] = "waiting for EyeChip"
            self.report(at, state="failed")

        for access, message in [("needs access", "lacks read/write access"),
                                ("not detected", "not visible"), ("ready", "may still be starting")]:
            with self.subTest(access=access):
                self.data["eye_tracking"]["state"] = "receiving; no gaze"
                self.publish()
                self.usb.return_value = access
                self.next_snapshot = fail
                with self.assertRaisesRegex(ipd.IpdError, message):
                    ipd.main()
        self.spawn.assert_not_called()

    def test_receiving_eye_data_does_not_report_a_usb_problem(self):
        self.data["eye_tracking"]["state"] = "receiving; no gaze"
        self.publish()
        self.usb.return_value = "needs access"
        self.next_snapshot = lambda at: self.report(at, state="failed")
        with self.assertRaisesRegex(ipd.IpdError, "both eyes"):
            ipd.main()
        self.usb.assert_not_called()

    def test_accessible_eye_tracker_can_start_during_adjustment(self):
        self.data["eye_tracking"]["state"] = "waiting for EyeChip"
        self.publish()
        self.usb.return_value = "ready"

        def succeed(at):
            self.data["eye_tracking"]["state"] = "gaze detected"
            self.report(at)

        self.next_snapshot = succeed
        ipd.main()
        self.assertIn("65.5 mm", self.stdout.getvalue())
        self.usb.assert_called_once_with()

    def test_motor_failure_keeps_its_own_message(self):
        def fail(at):
            self.data["eye_tracking"]["state"] = "waiting for EyeChip"
            self.report(at, state="failed")
            self.data["auto_ipd"]["message"] = "Motor command failed"

        self.next_snapshot = fail
        with self.assertRaisesRegex(ipd.IpdError, "Motor command failed"):
            ipd.main()
        self.usb.assert_not_called()

    def test_driver_done_without_physical_readback_times_out(self):
        self.next_snapshot = lambda at: self.report(at, actual=63)
        with patch.object(ipd, "ADJUST_SECONDS", 1):
            with self.assertRaisesRegex(ipd.IpdError, "physical readback"):
                ipd.main()
        self.spawn.assert_not_called()

    def test_old_completion_or_unsolicited_newer_request_is_not_success(self):
        self.next_snapshot = lambda at: self.report(at - 1)
        with patch.object(ipd, "ADJUST_SECONDS", 1):
            with self.assertRaisesRegex(ipd.IpdError, "in time"):
                ipd.main()
        self.next_snapshot = lambda at: self.report(at + 1)
        with self.assertRaisesRegex(ipd.IpdError, "superseded"):
            ipd.main()
        self.spawn.assert_not_called()

    def test_stale_or_unchanging_runtime_never_receives_request(self):
        self.now += 8
        with self.assertRaisesRegex(ipd.IpdError, "fresh Dream Air"):
            ipd.main()
        self.publish()
        with patch.object(self, "publish"):
            with self.assertRaisesRegex(ipd.IpdError, "Dream Air status"):
                ipd.main()
        self.assertFalse(self.settings.exists())

    def test_invalid_hardware_or_existing_driver_measurement(self):
        for key, value, error in [
            ("model", "DifferentHeadset", "Dream Air"),
            ("eye_tracking", {"enabled": False}, "Eye tracking"),
            ("ipd_mm", None, "physical lens"),
            ("auto_ipd", {"state": "running", "at": 10}, "in progress"),
        ]:
            with self.subTest(key=key), patch.dict(self.data, {key: value}):
                self.publish()
                with self.assertRaisesRegex(ipd.IpdError, error):
                    ipd.main()
                self.assertFalse(self.settings.exists())

    def test_driver_manual_override_from_another_terminal(self):
        self.data["manual_ipd_mm"] = "64.5"
        self.publish()
        with self.assertRaisesRegex(ipd.IpdError, "manual"):
            ipd.main()
        self.assertFalse(self.settings.exists())

    def test_minimum_stop_reports_just_below_nominal_range(self):
        self.data["ipd_mm"] = 57.89
        self.publish()
        self.next_snapshot = lambda at: self.report(at, target=58, actual=57.89)
        ipd.main()
        self.assertIn("57.89 mm", self.stdout.getvalue())

    def test_manual_override_is_preserved(self):
        self.settings.write_text('{"other":"setting","PIMAX_IPD_MM":"64.5"}')
        with self.assertRaisesRegex(ipd.IpdError, "manual"):
            ipd.main()
        self.assertEqual(self.settings.read_text(), '{"other":"setting","PIMAX_IPD_MM":"64.5"}')

    def test_stale_settings_are_not_reactivated(self):
        self.settings.write_text('{"PIMAX_BRIGHTNESS":"10"}')
        os.utime(self.settings, ns=(0, 0))
        with self.assertRaisesRegex(ipd.IpdError, "predate"):
            ipd.main()
        self.assertEqual(self.settings.read_text(), '{"PIMAX_BRIGHTNESS":"10"}')

    def test_legacy_driver_preserves_unverifiable_settings(self):
        del self.data["runtime_started_unix_ms"]
        self.publish()
        self.settings.write_text('{"future":"keep"}')
        with self.assertRaisesRegex(ipd.IpdError, "existing settings"):
            ipd.main()
        self.assertEqual(self.settings.read_text(), '{"future":"keep"}')
        self.settings.write_text('{"PIMAX_AUTO_IPD_AT":"10"}')
        self.socket_check.return_value = False
        self.next_snapshot = self.report
        ipd.main()
        self.assertIn("65.5 mm", self.stdout.getvalue())
        self.spawn.assert_not_called()

    def test_concurrent_adjustment_is_left_alone(self):
        fd = os.open(self.state, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ipd.IpdError, "already running"):
                ipd.main()
        finally:
            os.close(fd)
        self.assertFalse(self.settings.exists())

    def test_malformed_or_symlinked_settings_are_not_overwritten(self):
        self.settings.write_text("bad JSON")
        with self.assertRaises(ValueError):
            ipd.main()
        self.assertEqual(self.settings.read_text(), "bad JSON")
        real = self.runtime / "existing"
        self.settings.rename(real)
        self.settings.symlink_to(real)
        with self.assertRaises(OSError):
            ipd.main()
        self.assertTrue(self.settings.is_symlink())
        self.assertEqual(real.read_text(), "bad JSON")

    def test_status_does_not_write_or_notify(self):
        with patch.object(sys, "argv", ["pimax-ipd", "--status"]):
            ipd.main()
        self.assertEqual(self.stdout.getvalue(), "Physical lens spacing: 63 mm\n")
        self.usb.assert_not_called()
        self.assertFalse(self.settings.exists())
        self.spawn.assert_not_called()

    def test_status_shows_lens_spacing_and_eye_access_independently(self):
        self.data["ipd_mm"] = 57.89
        self.data["eye_tracking"]["state"] = "waiting for EyeChip"
        self.publish()
        self.usb.return_value = "needs access"
        with patch.object(sys, "argv", ["pimax-ipd", "--status"]):
            ipd.main()
        self.assertIn("Physical lens spacing: 57.89 mm", self.stdout.getvalue())
        self.assertIn("lacks read/write access", self.stdout.getvalue())
        self.assertFalse(self.settings.exists())
        self.spawn.assert_not_called()

    def test_eye_usb_discovery_uses_the_matching_device_node(self):
        sysfs = self.runtime / "sys"
        dev = self.runtime / "dev"
        eye = sysfs / "1-2"
        eye.mkdir(parents=True)
        for key, value in {"idVendor": "2104", "idProduct": "0561", "busnum": "1", "devnum": "9"}.items():
            (eye / key).write_text(value + "\n")
        node = dev / "001/009"
        self.assertEqual(eye_usb_access(sysfs, dev), "not detected")
        node.parent.mkdir(parents=True)
        node.touch()
        self.assertEqual(eye_usb_access(sysfs, dev), "ready")
        with patch("pimax_usb.os.access", return_value=False) as access:
            self.assertEqual(eye_usb_access(sysfs, dev), "needs access")
            access.assert_called_once_with(node, os.R_OK | os.W_OK)
        (eye / "idProduct").write_text("1234")
        self.assertEqual(eye_usb_access(sysfs, dev), "not detected")

    def test_secondary_notice_failure_does_not_invalidate_physical_result(self):
        self.next_snapshot = self.report
        self.spawn.side_effect = subprocess.TimeoutExpired("notice", 7)
        ipd.main()
        self.assertIn("65.5 mm", self.stdout.getvalue())
        self.assertIn("notice failed", self.stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
