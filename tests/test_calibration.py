import os
from pathlib import Path
import runpy
import socket
import stat
import struct
import sys
import tempfile
import time
import unittest
import zlib


BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
reader = runpy.run_path(str(BIN / "pimax-calibration"))


def factory_xml():
    camera = """
      <Camera id="{}">
        <Calibration size="640 480" focal_length="200 201" principal_point="320 240"
                     radial_distortion="0 0 0 0 0 0" />
        <Rig translation="0 0 0" rowMajorRotationMat="1 0 0 0 1 0 0 0 1" />
      </Camera>"""
    cams = "".join(camera.format(i) for i in range(4))
    return (f'<DeviceConfiguration>{cams}<SFConfig><Stateinit ombc="0 0 0" tbc="0 0 0" '
            'aBias="0 0 0" wBias="0 0 0" delta="0.002" /></SFConfig></DeviceConfiguration>').encode()


class CalibrationTest(unittest.TestCase):
    def test_matching_reply_and_exact_read_request(self):
        host, device = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with host, device:
            wrong = bytes.fromhex("4c 17 0a 00 01 30 00 10") + bytes(56)
            payload = bytes(range(16))
            reply = bytes.fromhex("4c 17 0a 00 01 20 01 10") + payload + bytes(40)
            os.write(device.fileno(), wrong)
            os.write(device.fileno(), reply)
            self.assertEqual(reader["read_block"](host.fileno(), 0x120, time.monotonic() + 1), payload)
            request = os.read(device.fileno(), 128)
            self.assertEqual(request, bytes.fromhex("00 58 07 0a 00 01 20 01 10") + bytes(56))

    def test_header_controls_read_length(self):
        xml = factory_xml()
        packed = zlib.compress(xml)
        for length in (len(packed), len(packed) - 2):
            header = struct.pack("<I", length).ljust(16, b"\0")
            blocks = header + packed + bytes(16)
            addresses = []

            def block_at(addr):
                addresses.append(addr)
                return blocks[addr:addr + 16]

            if length == len(packed):
                self.assertEqual(reader["read_document"](block_at), xml)
            else:
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    reader["read_document"](block_at)
            self.assertEqual(addresses, list(range(0, 16 + length, 16)))

    def test_checks_shape_and_camera_imu_offset(self):
        xml = factory_xml()
        result = reader["summary"](xml)
        self.assertEqual(len(result["cameras"]), 4)
        self.assertEqual(result["camera_imu_offset_seconds"], 0.002)
        with self.assertRaisesRegex(ValueError, "four cameras"):
            reader["summary"](xml.replace(b'id="3"', b'id="2"'))
        with self.assertRaisesRegex(ValueError, "delta"):
            reader["summary"](xml.replace(b'delta="0.002"', b'delta="nan"'))

    def test_export_is_private_and_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calibration.xml"
            reader["export"](b"first", path)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                reader["export"](b"second", path)
            self.assertEqual(path.read_bytes(), b"first")


if __name__ == "__main__":
    unittest.main()
