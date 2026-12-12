from contextlib import contextmanager
import errno
import os
import runpy
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


bin_dir = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(bin_dir))
from pimax_hid import find_interfaces, open_interfaces
imu = runpy.run_path(str(bin_dir / "pimax-imu"))


class ImuTest(unittest.TestCase):
    def test_reenumeration_closes_partial_set_and_retries_only_acquisition(self):
        closed = []

        @contextmanager
        def opening(node, mode):
            if node == "old2":
                raise OSError(errno.ENODEV, "re-enumerated")
            try:
                yield node
            finally:
                closed.append(node)

        first, second = {0: "old0", 2: "old2"}, {0: "new0", 2: "new2"}
        with (
            patch("pimax_hid.find_interfaces", side_effect=[first, second]) as discover,
            patch("pimax_hid.open_node", opening),
            patch("pimax_hid.time.sleep"),
        ):
            with self.assertRaisesRegex(FileNotFoundError, "during transfer"):
                with open_interfaces({0: os.O_RDONLY, 2: os.O_RDONLY}) as fds:
                    self.assertEqual(fds, second)
                    self.assertEqual(closed, ["old0"])
                    raise FileNotFoundError(errno.ENOENT, "during transfer")
            self.assertEqual(discover.call_count, 2)
            self.assertEqual(closed, ["old0", "new2", "new0"])

    def test_desktop_access_denial_remains_an_error_at_deadline(self):
        denial = PermissionError(errno.EACCES, "seat ACL missing")
        with patch("pimax_hid.find_interfaces", side_effect=denial):
            with self.assertRaises(PermissionError):
                with open_interfaces({2: os.O_RDONLY}, timeout=0):
                    self.fail("unexpectedly opened a device")

    def test_only_main_board_interface_two_is_selected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hidraw = root / "class" / "hidraw"
            hidraw.mkdir(parents=True)
            for index, (vid, pid, interface_number) in enumerate((
                ("34a4", "0044", "00"), ("34a4", "0042", "02"),
                ("aaaa", "0044", "02"), ("34a4", "0044", "02"),
            )):
                device = root / "devices" / str(index)
                interface = device / "interface"
                hid = interface / "hid"
                entry = hid / "hidraw" / f"hidraw{index}"
                entry.mkdir(parents=True)
                (entry / "device").symlink_to(hid)
                (hidraw / entry.name).symlink_to(entry)
                (interface / "bInterfaceNumber").write_text(interface_number)
                (device / "idVendor").write_text(vid)
                (device / "idProduct").write_text(pid)
            self.assertEqual(find_interfaces({2}, hidraw), {2: entry})
            # IF0 and IF2 each match on their own but belong to different boards.
            with self.assertRaisesRegex(OSError, "ambiguous"):
                find_interfaces({0, 2}, hidraw)
            (hidraw / "hidraw3").unlink()
            with self.assertRaisesRegex(OSError, "absent"):
                find_interfaces({2}, hidraw)

    def test_motion_samples_preserve_byte_order_and_sign(self):
        report = bytearray(64)
        report[:4] = bytes.fromhex("53 31 08 00")
        struct.pack_into("<I", report, 4, 0xfffffefe)
        struct.pack_into(">6h", report, 14, 2048, -2048, 0, 164, -164, 0)
        struct.pack_into(">6h", report, 30, -4096, 0, 1024, 0, 328, -328)
        self.assertIsNone(imu["decode"](report[:40]))
        self.assertIsNone(imu["decode"](report + b"\x00"))
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK)
        with os.fdopen(read_fd, "rb", 0) as reader, os.fdopen(write_fd, "wb", 0) as writer:
            writer.write(report)
            data, = imu["capture"](reader.fileno(), 1, 1)
        self.assertGreater(data["host_monotonic_ns"], 0)
        self.assertEqual(data["device_us"], 0xfffffefe)
        first, second = data["samples"]
        self.assertEqual(first["accel_g"], [1, -1, 0])
        self.assertEqual(second["accel_g"], [-2, 0, 0.5])
        for actual, expected in zip(first["gyro_dps"] + second["gyro_dps"],
                                    [10, -10, 0, 0, 20, -20]):
            self.assertAlmostEqual(actual, expected)

    def test_timeout_counts_only_valid_reports(self):
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK)
        with os.fdopen(read_fd, "rb", 0) as reader, os.fdopen(write_fd, "wb", 0) as writer:
            writer.write(bytes(64))
            with self.assertRaisesRegex(TimeoutError, r"0/1 IMU reports \(1 unrecognized"):
                list(imu["capture"](reader.fileno(), 1, 0.01))


if __name__ == "__main__":
    unittest.main()
