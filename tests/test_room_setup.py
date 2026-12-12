from contextlib import contextmanager, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch


main = runpy.run_path(str(Path(__file__).resolve().parents[1] / "runtime/room/setup.py"))["main"]


class RoomSetup(unittest.TestCase):
    def test_reject_shared_runtime_directory_before_creating_a_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            shared = Path(tmp) / "shared"
            shared.mkdir()
            shared.chmod(0o755)
            with patch.dict("os.environ", XDG_CONFIG_HOME=tmp, XDG_RUNTIME_DIR=str(shared)), \
                    patch("sys.argv", ["pimax-room-setup"]), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                main()
            self.assertFalse((Path(tmp) / "monado").exists())

    def test_matcher_displays_measured_progress_without_repeating_the_prompt(self):
        run_matcher = main.__globals__["run_matcher"]
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as terminal:
            scratch = Path(tmp)
            fake = scratch / "matcher"
            fake.write_text("#!/usr/bin/env sh\nprintf '%s\\n' 'guide move 0.0' 'guide move 0.9' "
                            "'guide recognising' 'guide aligning 0.0' 'guide aligning 0.5'\n")
            fake.chmod(0o700)
            status = scratch / "status"
            with patch.dict(main.__globals__, MATCHER=fake):
                run_matcher([], {}, status, "alignment failed")
            self.assertEqual(status.read_text(), "aligning\n0.500\n")
            self.assertEqual(terminal.getvalue().count("Face forward"), 1)
            self.assertIn("12 seconds", terminal.getvalue())

    def test_interrupt_removes_camera_buffer_before_waiting_for_driver(self):
        scan = main.__globals__["scan"]
        args = Mock(starting_height=None, controller_contact_height=None, floor_only=True)
        viewer = Mock(pid=123)
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            scratch = Path(tmp)
            frames = scratch / "frames"
            head = scratch / "head"
            def interrupt(*_args):
                frames.touch()
                head.touch()
                raise SystemExit(143)
            def verify_unlinked(**_kwargs):
                self.assertFalse(frames.exists())
                self.assertFalse(head.exists())
            viewer.wait.side_effect = verify_unlinked
            with patch("subprocess.Popen", return_value=viewer), patch.dict(main.__globals__, wait_for_cameras=interrupt):
                with self.assertRaises(SystemExit), scan(scratch, scratch, scratch, args):
                    self.fail("interrupted setup cannot publish a room")
            viewer.wait.assert_called_once()

    def test_only_panel_on_starts_the_visible_guide(self):
        wait = main.__globals__["wait_for_panel"]
        viewer = Mock()
        viewer.poll.return_value = None
        with tempfile.TemporaryDirectory() as tmp:
            panel = Path(tmp) / "panel"
            states = iter(("0", "1"))
            with patch("time.sleep", side_effect=lambda _: panel.write_text(next(states))) as sleep:
                wait(viewer, panel)
            self.assertEqual(sleep.call_count, 2)
            viewer.poll.return_value = 1
            with self.assertRaisesRegex(RuntimeError, "passthrough closed"):
                wait(viewer, panel)

    def test_fix_floor_uses_existing_map_and_preserves_it_on_contact_loss(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", XDG_CONFIG_HOME=tmp, XDG_RUNTIME_DIR=tmp), \
                patch("sys.argv", ["pimax-room-setup", "--floor-only"]), redirect_stdout(io.StringIO()):
            config = Path(tmp) / "monado/pimax_p3c"
            first = config / "rooms" / "first"
            first.mkdir(parents=True)
            for name, data in (("map.bin", b"landmarks"), ("room.json", b'{"keyframes":5}'),
                               ("room-setup.toml", b"floor_y=-1.25")):
                (first / name).write_bytes(data)
            (config / "room").symlink_to(first)

            @contextmanager
            def measure(room, runtime, scratch, args):
                self.assertTrue(args.floor_only)
                self.assertIsNone(args.controller_contact_height)
                self.assertEqual((room / "map.bin").read_bytes(), b"landmarks")
                self.assertEqual(json.loads((room / "room.json").read_text())["keyframes"], 5)
                (room / "room-setup.toml").write_text("floor_y=-1.60")
                raise RuntimeError("lost tracked palm")
                yield

            with patch.dict(main.__globals__, scan=measure), self.assertRaisesRegex(RuntimeError, "palm"):
                main()
            self.assertEqual((config / "room").resolve(), first)
            self.assertEqual((first / "room-setup.toml").read_text(), "floor_y=-1.25")
            self.assertEqual(list(first.parent.iterdir()), [first])

    def test_publish_only_a_complete_map_and_floor(self):
        @contextmanager
        def successful(room, runtime, scratch, height):
            (room / "map.bin").write_bytes(b"map")
            (room / "room-setup.toml").write_text("floor_y = -1.60\n")
            yield {"head_m": 1.60, "play_area": [2.0, 2.5]}

        @contextmanager
        def incomplete(room, runtime, scratch, height):
            (room / "map.bin").write_bytes(b"partial")
            raise RuntimeError("room not recognised")
            yield

        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", XDG_CONFIG_HOME=tmp, XDG_RUNTIME_DIR=tmp), \
                patch("sys.argv", ["pimax-room-setup"]), redirect_stdout(io.StringIO()):
            config = Path(tmp) / "monado/pimax_p3c"
            with patch.dict(main.__globals__, scan=successful):
                main()
            first = (config / "room").resolve(strict=True)
            self.assertTrue((first / "room-setup.toml").is_file())
            with patch.dict(main.__globals__, scan=incomplete), self.assertRaisesRegex(RuntimeError, "not recognised"):
                main()
            self.assertEqual((config / "room").resolve(), first)
            self.assertEqual(list((config / "rooms").iterdir()), [first])
            with patch.dict(main.__globals__, scan=successful):
                main()
            self.assertNotEqual((config / "room").resolve(), first)
