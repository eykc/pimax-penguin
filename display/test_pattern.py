import os
from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from Xlib import display


pattern = runpy.run_path(str(Path(__file__).with_name("pimax-pattern")))
Output = pattern["Output"]
select_output = pattern["choose"]
hmd = Output("DP-3", 4, True, 2, (2560, 0, 7104, 3840), 90)
laptop = Output("eDP-1", 5, False, 7, (0, 0, 2560, 1600), 100)


class PatternTest(unittest.TestCase):
    def test_checked_edid(self):
        base = bytearray(128)
        base[:12] = bytes.fromhex("00ffffffffffff0042d21910")
        base[-1] = -sum(base) % 256
        self.assertTrue(pattern["headset_edid"](base))
        base[-1] ^= 1
        self.assertFalse(pattern["headset_edid"](base))

    def test_target_is_the_separate_active_headset(self):
        self.assertIs(select_output([laptop, hmd], laptop.id), hmd)
        mirror = Output("DP-4", 8, False, hmd.crtc, hmd.rect, hmd.mode)
        partial = Output("HDMI-1", 9, False, 9, (2000, 5, 1280, 800), 33)
        another = Output("DP-5", 6, True, 0, (0, 0, 0, 0), 0)
        for outputs, primary in (([hmd], 0), ([laptop, hmd], hmd.id),
                                 ([laptop, hmd, another], 0), ([laptop, hmd, mirror], 0),
                                 ([hmd, partial], 0), ([laptop, another], 0)):
            with self.subTest(outputs=outputs):
                with self.assertRaises(ValueError):
                    select_output(outputs, primary)

    def test_active_scanout_and_transformed_desktop(self):
        ns = SimpleNamespace
        base = bytearray(128)
        base[:12] = bytes.fromhex("00ffffffffffff0042d21910")
        base[-1] = -sum(base) % 256
        root, dpy = Mock(), Mock()
        mode = ns(id=hmd.mode, width=7104, height=3840, dot_clock=2880000000,
                  h_total=8000, v_total=4000, flags=0)
        outs = {item.id: item for item in (laptop, hmd)}
        root.xrandr_get_screen_resources_current.return_value = ns(
            outputs=list(outs), config_timestamp=1, modes=[mode])
        root.xrandr_get_output_primary.return_value = ns(output=laptop.id)
        dpy.xrandr_get_output_info.side_effect = lambda i, ts: ns(
            status=0, name=outs[i].name, crtc=outs[i].crtc, connection=0)
        dpy.xrandr_get_output_property.side_effect = lambda i, atom, typ, off, size: ns(
            property_type=typ, value=base if i == hmd.id else b"")
        def crtc_info(crtc, timestamp):
            item = {laptop.crtc: laptop, hmd.crtc: hmd}[crtc]
            x, y, width, height = item.rect
            return ns(status=0, x=x, y=y, width=width, height=height, mode=item.mode, rotation=1)

        dpy.xrandr_get_crtc_info.side_effect = crtc_info
        identity = ns(**{f"matrix{r}{c}": 65536 if r == c else 0
                         for r in range(1, 4) for c in range(1, 4)})
        dpy.xrandr_get_crtc_transform.return_value = ns(current_transform=identity)
        dpy.xrandr_get_panning.return_value = ns(width=0, height=0)
        self.assertEqual(pattern["active_target"](dpy, root), (hmd, 90))
        identity.matrix11 = 131072
        with self.assertRaisesRegex(ValueError, "non-identity"):
            pattern["active_target"](dpy, root)

    @unittest.skipUnless(os.environ.get("PIMAX_TEST_XVFB") == "1", "requires isolated Xvfb")
    def test_private_virtual_screen(self):
        dpy = display.Display()
        try:
            self.assertEqual(dpy.get_display_name(), os.environ["DISPLAY"])
            # This test runs only on a private virtual screen from test.nix.
            self.assertEqual(dpy.screen().width_in_pixels, 8000)
            with self.assertRaisesRegex(ValueError, "found 0"):
                pattern["active_target"](dpy, dpy.screen().root)
            rect = (128, 0, 7104, 3840)
            self.assertEqual(pattern["show"](dpy, rect, 0.1), rect)
        finally:
            dpy.close()


if __name__ == "__main__":
    unittest.main()
