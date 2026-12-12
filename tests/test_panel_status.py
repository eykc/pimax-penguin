import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


bin_dir = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(bin_dir))
panel = runpy.run_path(str(bin_dir / "pimax-panel-status"))


class PanelStatusTest(unittest.TestCase):
    def test_forms_remain_separate_and_only_numeric_fields_escape(self):
        parse = panel["parse_line"]
        line = b"serial:private [I] \x1b[1metp_sts act_s sn_check:0 app_s:0 act_s:0\x1b[0m"
        self.assertEqual(parse(7, line), ("input", {"sn_check": 0, "app_s": 0, "act_s": 0}))
        self.assertEqual(parse(7, b"etp_sts act_s:2"), ("reported", {"act_s": 2}))
        self.assertEqual(parse(6, b"etp_sts ept_s:255 force:255"), ("reported", {"ept_s": 255, "force": 255}))
        self.assertIsNone(parse(7, b"unrelated act_s:2"))
        self.assertIsNone(parse(6, line))

    def test_reply_shape_and_fragmented_logs(self):
        reply = bytes.fromhex("4c 05 56 05 07 02 65").ljust(64, b"\0")
        self.assertIsNone(panel["reply_value"](reply, 6))
        self.assertIsNone(panel["reply_value"](reply[:-1], 7))
        first = b"etp_sts act_s sn_check:0 app_".ljust(64, b"\0")
        second = b"s:0 act_s:0\netp_sts act_s:2\n".ljust(64, b"\0")
        with (patch("os.write", return_value=65) as write, patch("os.read", side_effect=[reply, first, second]),
              patch("select.select", side_effect=[([10, 11], [], []), ([11], [], [])])):
            result = panel["query"](10, 11, 7)
            write.assert_called_once_with(10, bytes.fromhex("00 58 04 56 05 07").ljust(65, b"\0"))
            self.assertEqual((result["reply_value"], result["input"]["act_s"], result["reported"]["act_s"]),
                             (2, 0, 2))

    def test_timeout_retries_the_same_read_and_rejects_other_selectors(self):
        with patch("os.write", return_value=65) as write, patch("time.monotonic", side_effect=[0, 2, 2, 4]):
            with self.assertRaises(ValueError):
                panel["query"](0, 1, 3)
            with self.assertRaises(TimeoutError):
                panel["query"](0, 1, 6)
            request = bytes.fromhex("00 58 04 56 05 06").ljust(65, b"\0")
            self.assertEqual([call.args for call in write.call_args_list], [(0, request), (0, request)])

    def test_only_one_bridge_under_the_mainboard_hub(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hidraw = root / "hidraw"
            hidraw.mkdir()
            board = root / "usb3" / "3-2.4" / "3-2.4.1"
            def bridge(hub, index):
                device = hub / f"usb{index}"
                interface = device / "interface"
                hid = interface / "hid"
                node = hid / "hidraw" / f"hidraw{index}"
                node.mkdir(parents=True)
                (node / "device").symlink_to(hid)
                (hidraw / node.name).symlink_to(node)
                (device / "idVendor").write_text("34a4")
                (device / "idProduct").write_text("0043")
                (interface / "bInterfaceNumber").write_text("00")
                return node
            bridge(root / "usb3" / "3-5", 1)
            with self.assertRaisesRegex(OSError, "found 0"):
                panel["find_bridge"](board, hidraw)
            match = bridge(board.parent / "3-2.4.3", 2)
            self.assertEqual(panel["find_bridge"](board, hidraw), match)
            bridge(board.parent / "3-2.4.2", 3)
            with self.assertRaisesRegex(OSError, "found 2"):
                panel["find_bridge"](board, hidraw)


if __name__ == "__main__":
    unittest.main()
