from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
dashboard = runpy.run_path(str(BIN / "pimax-penguin"))


class DashboardTest(unittest.TestCase):
    def test_runtime_status_requires_a_private_directory_and_a_small_regular_file(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", XDG_RUNTIME_DIR=tmp):
            root = Path(tmp)
            path = dashboard["status_path"]()
            self.assertEqual(path, root / "pimax-p3c/status.json")
            path.parent.mkdir()
            path.write_bytes(b" " * 65537)
            self.assertEqual(dashboard["runtime_status"](path, 0), ({}, None))
            root.chmod(0o755)
            self.assertIsNone(dashboard["status_path"]())

    def test_eyes_hide_stale_directions_and_preserve_zero_angles(self):
        runtime = {"eye_tracking": {"state": "gaze detected", "eyes_detected": 1,
                   "yaw_deg": 0., "pitch_deg": 2.5}}
        current = dashboard["eye_status"](runtime, True)
        self.assertEqual(current["yaw_deg"], 0.)
        self.assertEqual(current["eyes_detected"], 1)
        expired = dashboard["eye_status"](runtime, False)
        self.assertIsNone(expired["eyes_detected"])
        self.assertIsNone(expired["yaw_deg"])
        self.assertEqual(expired["state"], "no current reading")

    def test_room_reports_the_selected_scan(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, XDG_CONFIG_HOME=temp):
            saved = dashboard["saved_room"]
            self.assertEqual(saved()["state"], "needs setup")
            room = Path(temp) / "monado/pimax_p3c/room"
            room.mkdir(parents=True)
            (room / "map.bin").touch()
            self.assertEqual(saved()["state"], "incomplete")
            (room / "room-setup.toml").write_text("floor_y = -1.64\nplay_area = [2.5, 2.0]\n")
            self.assertEqual(saved(), {"state": "saved", "estimated_play_area_m": [2.5, 2.0]})

    def test_freshness_and_charge(self):
        runtime = {"version": 1, "model": "DreamAir", "updated_unix_ms": 100000,
                   "controllers": {"left": {"connected": True, "battery_percent": 0},
                                   "right": {"connected": False, "battery_percent": 99}}}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "status.json"
            path.write_text(json.dumps(runtime))
            data, age = dashboard["runtime_status"](path, 101)
            self.assertEqual(age, 1)
            self.assertEqual(dashboard["controller"]("left", data, age, {}, 101)["battery_percent"], 0)
            self.assertIsNone(dashboard["controller"]("right", data, age, {}, 101)["battery_percent"])
            _, age = dashboard["runtime_status"](path, 120)
            stale = dashboard["controller"]("left", data, age, {}, 120)
            self.assertEqual(stale["state"], "stale")
            self.assertIsNone(stale["battery_percent"])
            self.assertEqual(stale["last_battery_percent"], 0)
            self.assertEqual(dashboard["runtime_status"](path, 90), ({}, None))
            path.write_text("invalid JSON")
            self.assertEqual(dashboard["runtime_status"](path, 120), ({}, None))

    def test_live_floor_confirmation_is_separate_from_the_saved_map(self):
        snapshot = dashboard["snapshot"]
        with patch.dict(snapshot.__globals__, find_interfaces=lambda _: {},
                        pimax_connectors=lambda: (), eye_usb_access=lambda: "ready",
                        saved_room=lambda: {"state": "saved"}):
            for applied, age, expected in [(True, 0, "floor applied"), (False, 0, "floor unconfirmed"),
                                           (None, 0, None), (True, 10, None)]:
                with self.subTest(applied=applied, age=age), patch.dict(
                    snapshot.__globals__, runtime_status=lambda *_: ({"room_offset_applied": applied}, age)
                ):
                    data = snapshot(Path("status.json"), {}, 0)
                    row = next(line for line in dashboard["lines"](data) if line.startswith("Room "))
                    if expected:
                        self.assertEqual(data["room"]["offset_applied"], applied)
                        self.assertIn(expected, row)
                    else:
                        self.assertNotIn("offset_applied", data["room"])
                        self.assertNotIn("floor", row)

    def test_runtime_timestamp_tracks_the_writer_and_freezes_when_stale(self):
        snapshot = dashboard["snapshot"]
        with tempfile.TemporaryDirectory() as temp, patch.dict(
            snapshot.__globals__, find_interfaces=lambda _: {}, pimax_connectors=lambda: (),
            eye_usb_access=lambda: "ready", saved_room=lambda: {"state": "saved"},
        ):
            path = Path(temp) / "status.json"
            for published, now, state in [(100, 101, "live"), (102, 103, "live"), (102, 108, "stale")]:
                path.write_text(json.dumps({"version": 1, "model": "DreamAir",
                                            "updated_unix_ms": published * 1000}))
                with patch.object(time, "time", return_value=now):
                    data = snapshot(path, {}, 0)
                self.assertEqual(data["headset"]["runtime_updated_unix_ms"], published * 1000)
                row = next(line for line in dashboard["lines"](data) if line.startswith("Runtime"))
                self.assertIn(state, row)
                self.assertIn(time.strftime("last update %H:%M:%S", time.localtime(published)), row)
            self.assertIn("snapshot", next(dashboard["lines"](data, one_shot=True)))

    def test_passive_heartbeat_and_stream_charge(self):
        packet = bytearray(64)
        packet[:5] = bytes.fromhex("4c 0f 37 02 48")
        packet[9] = 54
        packet[17:21] = bytes.fromhex("0f 37 03 48")
        packet[25] = 255
        self.assertEqual(list(dashboard["radio_reports"](0, packet)),
                         [("left", "linked", 54), ("right", "linked", None)])
        packet[:5] = bytes.fromhex("53 32 08 03 43")
        packet[46] = 0x80 | 100
        self.assertEqual(list(dashboard["radio_reports"](1, packet)), [("right", "streaming", 100)])
        self.assertFalse(list(dashboard["radio_reports"](0, packet)))
        self.assertFalse(list(dashboard["radio_reports"](1, packet[:-1])))

    def test_passive_sample_is_read_only_and_ages_out(self):
        history = {}
        with ExitStack() as stack:
            nodes, peers = {}, {}
            for i in (0, 1, 2):
                host, peer = socket.socketpair(type=socket.SOCK_SEQPACKET)
                nodes[i] = stack.enter_context(host).fileno()
                peers[i] = stack.enter_context(peer).fileno()

            @contextmanager
            def open_readonly(fd, mode):
                self.assertEqual(mode, os.O_RDONLY)
                yield fd

            packet = bytearray(64)
            packet[:5] = bytes.fromhex("4c 0f 37 02 48")
            packet[9] = 82
            os.write(peers[0], packet)
            with patch.dict(dashboard["listen"].__globals__, open_node=open_readonly):
                dashboard["listen"](nodes, 0.02, history)
            seen = history["left"][0]
            self.assertEqual(dashboard["controller"]("left", {}, None, history, seen + 1)["battery_percent"], 82)
            self.assertEqual(dashboard["controller"]("left", {}, None, history, seen + 6)["state"], "stale")

    def test_live_runtime_blocks_setup_before_spawning(self):
        with patch.dict(dashboard["action"].__globals__, runtime_status=lambda *_: ({}, 1)):
            with self.assertRaisesRegex(RuntimeError, "Close the current headset"):
                dashboard["action"]("s", Path("status.json"))

    def test_actions_reuse_launchers_and_respect_startup_scope(self):
        calls = dashboard["action"].__globals__
        with patch.dict(calls, runtime_status=lambda *_: ({}, None), command=lambda name: "/tools/" + name):
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "activating\n")):
                with self.assertRaisesRegex(RuntimeError, "session is running"):
                    dashboard["action"]("s", Path("status.json"))
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 3, "inactive\n")):
                self.assertEqual(dashboard["action"]("s", Path("status.json")), ["/tools/pimax-room-setup"])
                self.assertEqual(dashboard["action"]("f", Path("status.json")), ["/tools/pimax-room-setup", "--floor-only"])
                self.assertEqual(dashboard["action"]("e", Path("status.json")), ["/tools/pimax-eye"])
                self.assertEqual(dashboard["action"]("c", Path("status.json")), ["/tools/pimax-eye", "--calibrate"])
                self.assertEqual(dashboard["action"]("r", Path("status.json")),
                                 ["/tools/pimax-session", "--", "/tools/pimax-pair", "right"])
