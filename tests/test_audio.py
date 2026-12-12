from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


audio = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin/pimax-audio"))
route = audio["route"]
claim_speaker = audio["claim_speaker"]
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


class SpeakerClaim(unittest.TestCase):
    def claim(self, active_profile, default):
        ports = {
            "hdmi-output-0": {"properties": {"device.product.name": "Monitor"}, "profiles": ["output:hdmi-stereo"]},
            "hdmi-output-1": {"properties": {"device.product.name": "Pimax"},
                              "profiles": ["output:hdmi-stereo-extra1", "output:hdmi-surround-extra1"]},
        }
        inventory = {
            "cards": [{"name": "gpu", "active_profile": active_profile, "ports": ports}],
            "sinks": [{"name": "headset", "active_port": "hdmi-output-1", "properties": {"device.name": "gpu"}}],
        }
        undo = []
        with patch.dict(claim_speaker.__globals__, listing=inventory.__getitem__), patch("subprocess.run") as run:
            run.return_value = Mock(returncode=0, stdout=default + "\n")
            claim_speaker(undo)
        return [call.args[0] for call in run.call_args_list], undo

    def test_takes_the_card_from_a_monitor_and_becomes_the_default_output(self):
        commands, undo = self.claim("output:hdmi-stereo", "desktop")
        self.assertEqual(commands, [["pactl", "set-card-profile", "gpu", "output:hdmi-stereo-extra1"],
                                    ["pactl", "get-default-sink"],
                                    ["pactl", "set-default-sink", "headset"]])
        self.assertEqual(undo, [["pactl", "set-card-profile", "gpu", "output:hdmi-stereo"],
                                ["pactl", "set-default-sink", "desktop"]])

    def test_leaves_a_headset_that_already_has_the_card_and_the_default(self):
        commands, undo = self.claim("output:hdmi-surround-extra1", "headset")
        self.assertEqual(commands, [["pactl", "get-default-sink"]])
        self.assertEqual(undo, [])
