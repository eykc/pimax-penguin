import runpy
import sys
import tempfile
import unittest
from pathlib import Path


BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
from pimax_drm import edid_id

probe = runpy.run_path(str(BIN / "pimax-probe"))


class ProbeTest(unittest.TestCase):
    def test_usb_data_and_display_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usb = root / "bus/usb/devices"
            camera = usb / "4-2"
            (camera / "4-2:1.0/video4linux/video10").mkdir(parents=True)
            (camera / "idVendor").write_text("34a4")
            (camera / "idProduct").write_text("0014")
            (camera / "speed").write_text("5000")
            drm = root / "class/drm"
            connector = drm / "card2-DP-6"
            connector.mkdir(parents=True)
            (connector / "status").write_text("connected")
            (connector / "modes").write_text("7104x3840\n7104x3840\n")
            data = probe["report"](root)
            self.assertEqual([row["id"] for row in data["usb"]], ["34a4:0014"])
            self.assertEqual(data["usb"][0]["video_nodes"], ["video10"])
            self.assertIsNone(data["displays"][0]["edid_id"])
            self.assertEqual(data["displays"][0]["modes"], ["7104x3840"])

    def test_family_edid_requires_valid_base_block(self):
        base = bytearray(128)
        base[:12] = bytes.fromhex("00 ff ff ff ff ff ff 00 42 d2 19 10")
        base[-1] = -sum(base) % 256
        self.assertEqual(edid_id(base), "PVR:1019")
        self.assertIsNone(edid_id(base[:12]))
        base[-1] ^= 1
        self.assertIsNone(edid_id(base))
