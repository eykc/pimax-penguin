from pathlib import Path
import runpy
import sys
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(BIN))
headset_output = runpy.run_path(str(BIN / "pimax-x11-run"))["headset_output"]


def output(name="DP-2", primary=False, checksum=True, width=7104):
    edid = bytearray(128)
    edid[:12] = bytes.fromhex("00ffffffffffff0042d21910")
    edid[-1] = (-sum(edid) + int(not checksum)) % 256
    lines = ["\t\t" + edid[i:i + 16].hex() for i in range(0, 128, 16)]
    return "\n".join([f"{name} connected {'primary' if primary else ''}",
                      "\tEDID:", *lines, "\tnon-desktop: 0",
                      f"   {width}x3840    90.00* 72.00"])


class PrepareTest(unittest.TestCase):
    def test_multiple_connectors(self):
        props = "Screen 0: minimum 1 x 1\neDP-1 connected primary\n   2560x1600  60.0\n"
        self.assertEqual(headset_output(props + output()), ("DP-2", 0))
        self.assertIsNone(headset_output(props + output(checksum=False)))
        self.assertIsNone(headset_output(props + output(width=3840)))
        leased = output().replace("connected", "disconnected").replace("non-desktop: 0", "non-desktop: 1")
        self.assertEqual(headset_output(leased), ("DP-2", 1))
        self.assertIsNone(headset_output(output().replace("connected", "disconnected")))

    def test_refuses_primary_and_ambiguous_headsets(self):
        with self.assertRaisesRegex(ValueError, "primary"):
            headset_output(output(primary=True))
        with self.assertRaisesRegex(ValueError, "multiple"):
            headset_output(output() + "\n" + output("DP-3"))

    def test_distinguishes_leased_output_from_transient_mode(self):
        hidden = output().replace("connected", "disconnected").replace("non-desktop: 0", "non-desktop: 1")
        hidden = hidden.rsplit("\n", 1)[0] + "\n\tCRTCs:    "
        with self.assertRaisesRegex(BlockingIOError, "DP-2 has no available CRTCs"):
            headset_output(hidden)
        probing = hidden + "0 1 2 3\n  640x480 (0x30) 25.175MHz"
        self.assertIsNone(headset_output(probing))
        self.assertEqual(headset_output(probing + "\n  7104x3840 (0x62) 2600MHz"), ("DP-2", 1))
