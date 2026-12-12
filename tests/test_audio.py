from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


audio = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin/pimax-audio"))
route = audio["route"]
speaker = audio["speaker"]
claim_speaker = audio["claim_speaker"]
release_speaker = audio["release_speaker"]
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
            route("game", "mic", speaker(inventory["cards"], inventory["sinks"]))
        move.assert_called_once_with(["pactl", "move-sink-input", "6", "sink3"])


class SpeakerClaim(unittest.TestCase):
    def pactl(self, function, claim, default, sinks=("headset",), active_profile="output:hdmi-stereo"):
        """Run a claim or release against one GPU card; return the pactl commands and the result."""
        ports = {
            "hdmi-output-0": {"properties": {"device.product.name": "Monitor"}, "profiles": ["output:hdmi-stereo"]},
            "hdmi-output-1": {"properties": {"device.product.name": "Pimax"},
                              "profiles": ["output:hdmi-stereo-extra1", "output:hdmi-surround-extra1"]},
        }
        inventory = {
            "cards": [{"name": "gpu", "active_profile": active_profile, "ports": ports}],
            "sinks": [{"name": name, "active_port": "hdmi-output-1", "properties": {"device.name": "gpu"}}
                      for name in sinks],
        }
        with patch.dict(claim_speaker.__globals__, listing=inventory.__getitem__), patch("subprocess.run") as run:
            run.return_value = Mock(returncode=0, stdout=default + "\n")
            result = function(claim)
        return [call.args[0] for call in run.call_args_list], result

    def test_takes_the_card_from_a_monitor_then_waits_for_the_headset_output(self):
        claim = {}
        commands, sink = self.pactl(claim_speaker, claim, "desktop", sinks=())
        self.assertEqual(commands, [["pactl", "set-card-profile", "gpu", "output:hdmi-stereo-extra1"]])
        self.assertIsNone(sink)
        self.assertEqual(claim, {"profile": ["gpu", "output:hdmi-stereo"]})

    def test_makes_the_headset_the_default_output(self):
        claim = {}
        commands, sink = self.pactl(claim_speaker, claim, "desktop", active_profile="output:hdmi-stereo-extra1")
        self.assertEqual(commands, [["pactl", "get-default-sink"], ["pactl", "set-default-sink", "headset"]])
        self.assertEqual(sink["name"], "headset")
        self.assertEqual(claim, {"default": ["headset", "desktop"]})

    def test_bluetooth_headphones_are_used_when_asked_for_and_connected(self):
        prefer_bluetooth = lambda claim: claim_speaker(claim, bluetooth=True)
        claim = {}
        commands, sink = self.pactl(prefer_bluetooth, claim, "desktop", sinks=("headset", "bluez_output.AA_BB.1"))
        self.assertEqual(commands, [["pactl", "get-default-sink"],
                                    ["pactl", "set-default-sink", "bluez_output.AA_BB.1"]])
        self.assertEqual(sink["name"], "bluez_output.AA_BB.1")
        self.assertEqual(claim, {"default": ["bluez_output.AA_BB.1", "desktop"]})

        commands, sink = self.pactl(prefer_bluetooth, {}, "desktop", active_profile="output:hdmi-stereo-extra1")
        self.assertEqual(sink["name"], "headset")

    def test_release_puts_the_card_and_the_default_back(self):
        claim = {"profile": ["gpu", "output:hdmi-stereo"], "default": ["headset", "desktop"]}
        commands, _ = self.pactl(release_speaker, claim, "headset")
        self.assertEqual(commands, [["pactl", "get-default-sink"],
                                    ["pactl", "set-default-sink", "desktop"],
                                    ["pactl", "set-card-profile", "gpu", "output:hdmi-stereo"]])

    def test_release_keeps_an_output_the_user_chose_during_the_session(self):
        commands, _ = self.pactl(release_speaker, {"default": ["headset", "desktop"]}, "bluetooth")
        self.assertEqual(commands, [["pactl", "get-default-sink"]])
