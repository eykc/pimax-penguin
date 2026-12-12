from contextlib import ExitStack, redirect_stderr
import io
import os
from pathlib import Path
import runpy
import select
import socket
import sys
import threading
import unittest


BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
pair = runpy.run_path(str(BIN / "pimax-pair"))


class PairTest(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.host = {}
        self.board = {}
        for iface in (0, 1, 3):
            host, board = socket.socketpair(type=socket.SOCK_SEQPACKET)
            self.host[iface] = stack.enter_context(host).fileno()
            self.board[iface] = stack.enter_context(board).fileno()

    def assert_no_write(self):
        self.assertFalse(select.select([self.board[0]], [], [], 0)[0])

    def test_only_advancing_target_packets_prove_streaming(self):
        def radio(slot, tick):
            return (bytes((0x53, 0x32, 8, slot, 0x43, 0, 0, 0)) +
                    tick.to_bytes(4, "little") + bytes(52))

        for slot, tick in ((2, 22), (2, 23), (3, 123), (3, 123)):
            os.write(self.board[1], radio(slot, tick))
        result = pair["run"](self.host, "right", check=True, listen_seconds=0.02)
        self.assertEqual(result["status"], "no-radio-evidence")
        for tick in (0xfffffff0, 123):
            os.write(self.board[1], radio(3, tick))
        result = pair["run"](self.host, "right", listen_seconds=0.02)
        self.assertEqual(result["status"], "streaming")
        self.assert_no_write()

    def test_packed_target_beacon_skips_pairing(self):
        packet = bytearray(64)
        packet[:5] = bytes.fromhex("4c 0f 37 02 48")
        packet[17:21] = bytes.fromhex("0f 37 03 48")
        os.write(self.board[0], packet)
        result = pair["run"](self.host, "right", listen_seconds=0.02)
        self.assertEqual(result["status"], "radio-linked")
        self.assert_no_write()

    def attempt(self, side, logs):
        writes = []

        def firmware():
            if select.select([self.board[0]], [], [], 1)[0]:
                writes.append(os.read(self.board[0], 128))
                os.write(self.board[0], bytes.fromhex("4c 04 04 00 01 07") + bytes(58))
                for chunk in logs:
                    os.write(self.board[3], chunk.ljust(64, b"\0"))

        worker = threading.Thread(target=firmware)
        worker.start()
        with redirect_stderr(io.StringIO()):
            result = pair["run"](self.host, side, listen_seconds=0.005, pair_seconds=0.1)
        worker.join()
        slot = 3 if side == "right" else 2
        self.assertEqual(writes, [bytes((0, 0x58, 4, 4, 0, slot)) + bytes(59)])
        self.assert_no_write()
        self.assertTrue(result["acknowledged"])
        return result["status"]

    def test_one_write_and_split_firmware_verdict(self):
        status = self.attempt("right", [b"eSpiCmdStartPair\nradio_pair_", b"success_process\n"])
        self.assertEqual(status, "firmware-paired")

    def test_ack_without_firmware_outcome_is_inconclusive(self):
        self.assertEqual(self.attempt("left", []), "no-pairing-confirmation")

    def test_explicit_firmware_timeout(self):
        status = self.attempt("right", [b"eSpiCmdStartPair\nradio_pair_cancel_or_timeout_process\n"])
        self.assertEqual(status, "cancelled-or-timed-out")
