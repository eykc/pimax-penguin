import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
from pimax_drm import detect_gpu

headset_gpu = runpy.run_path(str(ROOT / "runtime/pimax-openxr"))["headset_gpu"]


class GpuDetection(unittest.TestCase):
    def drm(self, cards):
        """A sysfs tree of idle graphics cards: {card: (driver, PCI vendor, connectors)}."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for card, (driver, vendor, connectors) in cards.items():
            device = root / card / "device"
            device.mkdir(parents=True)
            (device / "vendor").write_text(vendor)
            (root / "drivers" / driver).mkdir(parents=True)
            (device / "driver").symlink_to(root / "drivers" / driver)
            for connector in connectors:
                (root / f"{card}-{connector}").mkdir()
                (root / f"{card}-{connector}/status").write_text("disconnected")
        return root

    def test_an_idle_headset_is_found_on_a_host_with_one_vendor(self):
        self.assertEqual(detect_gpu(self.drm({"card1": ("nvidia", "0x10de", ["DP-1"])})), "nvidia")

    def test_an_idle_headset_is_ambiguous_between_two_vendors_until_a_wake_names_its_connector(self):
        drm = self.drm({"card1": ("amdgpu", "0x1002", ["DP-1"]), "card2": ("nvidia", "0x10de", ["DP-3"])})
        with self.assertRaisesRegex(ValueError, "cannot determine"):
            detect_gpu(drm)
        self.assertEqual(detect_gpu(drm, woken=["card2-DP-3"]), "nvidia")

    def test_the_launcher_wakes_the_headset_only_when_detection_fails(self):
        detect = Mock(side_effect=[ValueError("ambiguous"), "nvidia"])
        wake = Mock(stdout=json.dumps({"edid_during": ["card2-DP-3"]}).encode())
        with patch.dict(headset_gpu.__globals__, detect_gpu=detect), patch("subprocess.run", return_value=wake) as run:
            self.assertEqual(headset_gpu(), "nvidia")
        self.assertEqual(run.call_args.args[0], ["@wake@", "--seconds", "4"])
        detect.assert_called_with(woken=["card2-DP-3"])

        detect = Mock(return_value="amd")
        with patch.dict(headset_gpu.__globals__, detect_gpu=detect), patch("subprocess.run") as run:
            self.assertEqual(headset_gpu(), "amd")
        run.assert_not_called()
