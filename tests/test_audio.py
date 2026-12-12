from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


audio = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin/pimax-audio"))
route = audio["route"]
wait_for_microphone = audio["wait_for_microphone"]
MIC = "alsa_input.usb-Pimax_Corporation_Pimax_Dream_Air_serial-04.analog-stereo"


class AudioRouting(unittest.TestCase):
    def test_waits_for_usb_source_after_receiver_wakes(self):
        desktop = {"name": "alsa_input.pci-desktop.analog-stereo"}
        sources = Mock(side_effect=[[desktop], [desktop, {"name": MIC}]])
        with patch.dict(wait_for_microphone.__globals__, listing=sources), patch("time.sleep"):
            self.assertEqual(wait_for_microphone(), MIC)

    def test_missing_microphone_times_out(self):
        with patch.dict(wait_for_microphone.__globals__, listing=lambda _: []):
            with self.assertRaisesRegex(TimeoutError, "microphone did not appear"):
                wait_for_microphone(timeout=0)

    def test_ambiguous_microphones_fail_immediately(self):
        sources = [{"name": MIC}, {"name": MIC.replace("serial", "another")}]
        with patch.dict(wait_for_microphone.__globals__, listing=lambda _: sources), patch("time.sleep") as sleep:
            with self.assertRaisesRegex(ValueError, "found 2"):
                wait_for_microphone()
            sleep.assert_not_called()

    def test_move_only_own_stream_to_matching_active_card_and_port(self):
        port = "hdmi-output-3"
        device = {"name": "gpu", "ports": {port: {"properties": {"device.product.name": "Pimax"}}}}
        def sink(index, card, active_port):
            return {"index": index, "name": f"sink{index}", "active_port": active_port,
                    "properties": {"device.name": card}}

        inventory = {
            "cards": [device],
            "sinks": [sink(1, "other", port), sink(2, "gpu", "hdmi-output-0"), sink(3, "gpu", port)],
            "sources": [{"index": 4, "name": "mic"}],
            "source-outputs": [],
            "sink-inputs": [
                {"index": 5, "sink": 1, "properties": {}},
                {"index": 6, "sink": 1, "properties": {"pimax.session": "game"}},
                {"index": 7, "sink": 3, "properties": {"pimax.session": "game"}},
            ],
        }
        with patch.dict(route.__globals__, listing=inventory.__getitem__), patch("subprocess.run") as move:
            route("game", "mic")
        move.assert_called_once_with(["pactl", "move-sink-input", "6", "sink3"])
