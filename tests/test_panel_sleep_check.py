from pathlib import Path
import io
import runpy
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
import unittest
from unittest.mock import Mock, patch


tool = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/check-panel-sleep"))
Observation = tool["Observation"]
FOCUS = "XrEventDataSessionStateChanged: state XR_SESSION_STATE_VISIBLE->XR_SESSION_STATE_FOCUSED"
ON = "session::log] panel: 123->[I] Panel ON"
OFF = "session::log] panel: 456->[I] Panel OFF"
IDLE = "Dream Air idle: panel OFF acknowledged"
WAKE = "Dream Air motion: panel ON acknowledged"


class PanelSleepCheck(unittest.TestCase):
    def test_physical_panel_cycle_can_precede_command_ack(self):
        state = Observation()
        for line in (FOCUS, ON, OFF, IDLE):
            state.observe(line)
        self.assertTrue(state.asleep())
        self.assertFalse(state.awake_again())
        state.observe(ON)
        self.assertFalse(state.awake_again())
        state.observe(WAKE)
        self.assertTrue(state.awake_again())

    def test_rejects_acknowledgements_without_hardware_transition(self):
        state = Observation()
        for line in (OFF, ON, FOCUS, IDLE, WAKE, ON):
            state.observe(line)
        self.assertFalse(state.asleep())
        self.assertFalse(state.awake_again())
        with self.assertRaisesRegex(RuntimeError, "session ended"):
            state.observe("->XR_SESSION_STATE_STOPPING")

    def test_sony_power_down_and_mipi_off_can_confirm_idle(self):
        state = Observation()
        for line in (FOCUS, ON, IDLE, "panel: ... mipitx enabled: 0"):
            state.observe(line)
        self.assertFalse(state.asleep())
        state.observe("panel: ... [sony_panel_power_off][1] i")
        self.assertTrue(state.asleep())
        state.observe(WAKE)
        self.assertFalse(state.awake_again())
        state.observe(ON)
        self.assertTrue(state.awake_again())

    def test_one_child_exits_on_enter_and_disables_scanout(self):
        run = tool["run"]
        popen = subprocess.Popen
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            connector = root / "card1-DP-2"
            connector.mkdir()
            scanout = connector / "enabled"
            scanout.write_text("enabled")
            def launch(cmd, **kwargs):
                self.assertEqual(cmd[:4], [root / "bin/pimax-session", "--seconds", "125", "--"])
                self.assertEqual(kwargs["env"]["PIMAX_SCREEN_OFF_TIMEOUT"], "3")
                self.assertEqual(cmd[-7:], [root / "bin/pimax-openxr", "stdbuf", "-oL", "-eL",
                                            "hello_xr", "-g", "Vulkan2"])
                child = ("import sys; from pathlib import Path; "
                         "print(sys.argv[1], flush=True); "
                         "assert input() == ''; Path(sys.argv[2]).write_text('disabled')")
                events = "\n".join((FOCUS, ON, IDLE, OFF, WAKE, ON))
                return popen([sys.executable, "-c", child, events, str(scanout)], **kwargs)

            output = io.StringIO()
            with patch.dict(run.__globals__, command=lambda name: root / "bin" / name,
                            DRM=root, check_available=Mock(),
                            pimax_connectors=lambda: (connector.name,)), \
                 patch("subprocess.Popen", side_effect=launch) as launched, \
                 patch("tempfile.tempdir", directory), redirect_stdout(output):
                run(False)
            launched.assert_called_once()
            self.assertEqual(scanout.read_text(), "disabled")
            self.assertIn("one session", output.getvalue())

    def watch_timeline(self, events, idle_only=False, failure=None):
        # Feed real log lines at virtual monotonic times, including during silence.
        watch = tool["watch"]
        clock = Mock()
        now = 0
        def advance(seconds):
            nonlocal now
            now += seconds
        clock.monotonic.side_effect = lambda: now
        clock.sleep.side_effect = advance
        pending = iter(events)
        event = next(pending, None)
        class Log:
            def __iter__(self):
                nonlocal event
                while event and event[0] <= now:
                    yield event[1]
                    event = next(pending, None)
        messages = []
        def announce(message, flush):
            self.assertTrue(flush)
            messages.append((now, message))
        probe = Mock(return_value=("card1-DP-2",))
        with patch.dict(watch.__globals__, time=clock, print=announce, pimax_connectors=probe):
            child = Mock()
            child.poll.return_value = None
            if failure:
                with self.assertRaisesRegex(RuntimeError, failure):
                    watch(child, Log(), set(), idle_only)
            else:
                watch(child, Log(), set(), idle_only)
        probe.assert_called_once()
        return now, messages

    def test_late_start_and_focus_allow_full_pickup_and_bridge_time(self):
        elapsed, messages = self.watch_timeline([
            (55, ON), (59, OFF), (59, IDLE), (92, FOCUS), (103.5, WAKE), (117, ON),
        ])
        cue_time, cue = next(m for m in messages if "Pick up" in m[1])
        self.assertLess(cue_time, 60)
        self.assertIn("45 seconds", cue)
        self.assertGreater(cue_time + 45, 103.5)
        self.assertGreaterEqual(elapsed, 117)
        self.assertLess(elapsed, 118)

    def test_silent_pickup_timeout_starts_at_cue(self):
        elapsed, messages = self.watch_timeline([(31, ON), (35, IDLE), (35, OFF)],
                                                failure="within 45 seconds of the pickup cue")
        cue_time = next(t for t, message in messages if "Pick up" in message)
        self.assertAlmostEqual(elapsed - cue_time, 45)

    def test_focus_and_bridge_confirmation_required_after_motion(self):
        for missing in (ON, FOCUS):
            final = FOCUS if missing == ON else ON
            with self.subTest(missing=missing):
                elapsed, _ = self.watch_timeline([(3, ON), (6, IDLE), (6, OFF), (10, WAKE), (11, final)],
                                                 failure="missing bridge ON or OpenXR focus")
                self.assertGreaterEqual(elapsed, 25)

    def test_silent_unattended_session_leaves_time_for_shutdown(self):
        elapsed, messages = self.watch_timeline([], idle_only=True, failure="No initial panel ON")
        self.assertLess(elapsed, 45)
        self.assertFalse(messages)

    def test_real_early_process_exit_is_detected(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        self.assertEqual(child.wait(timeout=3), 0)
        with self.assertRaisesRegex(RuntimeError, "client exited before verification"):
            tool["watch"](child, io.StringIO(""), set(), idle_only=False)

    def test_scope_in_use_refuses_early(self):
        check = tool["check_available"]
        with patch("subprocess.run", return_value=Mock(stdout="active\n")):
            with self.assertRaisesRegex(RuntimeError, "busy"):
                check()


if __name__ == "__main__":
    unittest.main()
