import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import math

import gaze


def capture(points, count=12):
    file = io.StringIO()
    out = csv.writer(file)
    out.writerow(("target", "target_yaw_deg", "target_pitch_deg", "gaze_x", "gaze_y", "gaze_z"))
    for i, (target_yaw, target_pitch) in enumerate(gaze.TARGETS):
        yaw, pitch = map(math.radians, points(target_yaw, target_pitch))
        for _ in range(count):
            out.writerow((i, target_yaw, target_pitch, math.sin(yaw) * math.cos(pitch),
                          math.sin(pitch), -math.cos(yaw) * math.cos(pitch)))
    file.seek(0)
    return file


class Calibration(unittest.TestCase):
    def test_known_offset_saved_for_headset(self):
        values, error = gaze.fit(capture(lambda y, p: (y+3, p-2)))
        for a, b in zip(values, (1, 0, -3, 0, 1, 2)):
            self.assertAlmostEqual(a, b, places=5)
        self.assertLess(error, 0.01)
        with tempfile.TemporaryDirectory() as d, patch.dict("os.environ", XDG_CONFIG_HOME=d):
            status = Path(d) / "status.json"
            status.write_text(json.dumps(dict(model="DreamAir", serial="Test-1", updated_unix_ms=2000,
                                              eye_tracking={"calib": list(gaze.IDENTITY)})))
            path = gaze.destination(status, 1)
            self.assertEqual(path, Path(d) / "monado/pimax_p3c/calibration/Test-1.gaze")
            gaze.save(path, values)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(len(path.read_text().split(",")), 6)
            with self.assertRaises(ValueError):
                gaze.destination(status, 3)

    def test_missing_frozen_and_inconsistent_gaze(self):
        for stream in (capture(lambda y, p: (y, p), 1), capture(lambda y, p: (0, 0)),
                       capture(lambda y, p: (y, 2*y)),
                       capture(lambda y, p: (20 if (y, p) == (0, 0) else y, p))):
            with self.assertRaises(ValueError):
                gaze.fit(stream)

    def test_fit_separates_scale_cross_axis_and_offset(self):
        values, error = gaze.fit(capture(lambda y, p: (1.2*y + 0.1*p + 3, -0.2*y + 0.8*p - 2)))
        for a, b in zip(values, (0.8, -0.1, -2.6, 0.2, 1.2, 1.8)):
            self.assertAlmostEqual(a, b / 0.98)
        self.assertLess(error, 0.01)

    def test_invalid_rays(self):
        for ray in ((0, 0, 0), (1, 0, 1), (float("nan"), 0, -1)):
            with self.assertRaises(ValueError):
                gaze.angles(dict(zip(("gaze_x", "gaze_y", "gaze_z"), ray)))

    def test_private_session_directory(self):
        with tempfile.TemporaryDirectory() as root:
            private = Path(root, "runtime")
            private.mkdir(mode=0o700)
            alias = Path(root, "alias")
            alias.symlink_to(private)
            with patch.dict("os.environ", XDG_RUNTIME_DIR=str(private)):
                self.assertEqual(gaze.runtime_directory(), private)
                private.chmod(0o755)
                with self.assertRaises(ValueError):
                    gaze.runtime_directory()
            private.chmod(0o700)
            for invalid in ("", ".", str(alias)):
                with patch.dict("os.environ", XDG_RUNTIME_DIR=invalid), self.assertRaises(ValueError):
                    gaze.runtime_directory()


if __name__ == "__main__":
    unittest.main()
