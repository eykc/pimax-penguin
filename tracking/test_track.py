import runpy
from pathlib import Path
import tempfile
import unittest


track = runpy.run_path(str(Path(__file__).with_name("pimax-track")))
end = 10_000_000_000


def report(fully_tracked=10, last_tracked=end):
    return dict(start_ns=1, end_ns=end, last_tracked_ns=last_tracked, fully_tracked=fully_tracked,
                position_changes=0, max_displacement_m=0.0, position_delta_m=[0., 0., 0.])


class TrackingTest(unittest.TestCase):
    def test_stationary_with_fresh_tracking(self):
        result = track["summarize"](report(), [end - 100_000_000, end - 50_000_000])
        self.assertTrue(result["tracking_verified"])
        self.assertEqual(result["max_displacement_m"], 0.0)

    def test_flags_alone_or_stale_samples_fail(self):
        for times in ([], [end - 10], [2, end - 1_000_000_001]):
            with self.subTest(times=times):
                self.assertFalse(track["summarize"](report(), times)["tracking_verified"])
        fresh_times = [end - 100, end - 1]
        self.assertFalse(track["summarize"](report(last_tracked=2), fresh_times)["tracking_verified"])
        missing = track["summarize"](report(fully_tracked=0, last_tracked=0), fresh_times)
        self.assertFalse(missing["tracking_verified"])
        self.assertIsNone(missing["max_displacement_m"])
        self.assertIsNone(missing["position_delta_m"])

    def test_only_distinct_measurements_inside_observation_count(self):
        with tempfile.TemporaryDirectory() as directory:
            csv = Path(directory) / "tracking.csv"
            self.assertEqual(track["measurements"](csv, 10, 20), [])
            csv.write_text("#timestamp [ns],x,y,z\n9,1,2,3\n10,1,2,3\n10,1,2,3\n20,2,3,4\n21,2,3,4\n")
            self.assertEqual(track["measurements"](csv, 10, 20), [(10, (1, 2, 3)), (20, (2, 3, 4))])

    def test_stationary_tolerance_resets_and_coverage(self):
        # One errant pose does not move the median anchor or the 95th percentile.
        points = [(i * 100_000_000, (10 if i == 0 else 0, 0, 0)) for i in range(100)]
        def measure(points, resets=0):
            return track["stationary_metrics"](points, end, .03, resets)["stationary_passed"]
        self.assertTrue(measure(points))
        self.assertFalse(measure(points, resets=1))
        self.assertFalse(measure(points[-5:]))
        self.assertFalse(measure(points[:30] + points[-30:]))
        self.assertFalse(measure([]))
        drifted = [(t, (x + i * .001, y, z)) for i, (t, (x, y, z)) in enumerate(points)]
        self.assertFalse(measure(drifted))


if __name__ == "__main__":
    unittest.main()
