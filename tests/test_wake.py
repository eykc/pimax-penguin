import os
from pathlib import Path
import runpy
import socket
import sys
import unittest
from unittest.mock import Mock


bin_dir = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(bin_dir))
wake = runpy.run_path(str(bin_dir / "pimax-wake"))


class WakeTest(unittest.TestCase):
    def test_existing_display_skips_all_hid_io(self):
        result = wake["experiment"](-1, -1, 1, lambda: ("card2-DP-1",))
        self.assertEqual(result["edid_before"], ["card2-DP-1"])
        self.assertEqual(result["wake_writes"], 0)
        self.assertEqual(result["heartbeat_writes"], 0)

    def run_window(self, acknowledge):
        # Each socket write is one synthetic hidraw report.
        host, board = socket.socketpair(type=socket.SOCK_SEQPACKET)
        reader, sensor = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with host, board, reader, sensor:
            for endpoint in (host, board, reader, sensor):
                endpoint.setblocking(False)
            os.write(board.fileno(), bytes.fromhex("4c 04 1a 05 01 07"))  # Truncated.
            if acknowledge:
                os.write(board.fileno(), bytes.fromhex("4c 04 1a 05 01 07") + bytes(58))
            os.write(sensor.fileno(), bytes.fromhex("53 31 08 00") + bytes(60))
            # A transient EDID appears on the first scan and disappears by the end.
            observe = Mock(side_effect=[(), ("card2-DP-1",), ()])
            result = wake["experiment"](host.fileno(), reader.fileno(), 0.6, observe)
            frames = []
            while True:
                try:
                    frames.append(os.read(board.fileno(), 128))
                except BlockingIOError:
                    break
        expected_wake = bytes.fromhex("00 58 06 1a 05 01") + bytes(59)
        expected_heartbeat = bytes.fromhex("00 58 04 39") + bytes(61)
        self.assertEqual(frames[0], expected_wake)
        self.assertEqual(set(frames), {expected_wake, expected_heartbeat})
        self.assertEqual(frames.count(expected_wake), 1 if acknowledge else 2)
        self.assertEqual(result["wake_acknowledged"], acknowledge)
        self.assertEqual(result["imu_reports"], 1)
        self.assertEqual(result["edid_during"], ["card2-DP-1"])
        self.assertEqual(result["heartbeat_writes"], frames.count(expected_heartbeat))

    def test_acknowledged_wake_sends_only_heartbeats_afterward(self):
        self.run_window(True)

    def test_unacknowledged_wake_retries_once(self):
        self.run_window(False)
