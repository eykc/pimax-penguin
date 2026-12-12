"""Check the compositor's eye images on a private 24-bit Xvfb screen."""

import subprocess
import sys
import time
from itertools import groupby
from pathlib import Path

from Xlib import X, display


def classify(blue, green, red):
    if min(red, green, blue) > 220:
        return "white"
    if min(green, blue) > 90 and 1.3 * red < green:
        return "teal"
    if red > 150 and green > 60 and 1.4 * blue < green:
        return "amber"
    return None


def find_stereo_pattern(root):
    expected = ["teal", "white", "teal", "amber", "white", "amber", "white", "amber"]
    geometry = root.get_geometry()
    for y in range(50, geometry.height, 50):
        data = root.get_image(0, y, geometry.width, 1, X.ZPixmap, 0xFFFFFFFF).data
        colors = (classify(*pixel) for pixel in zip(data[::4], data[1::4], data[2::4]))
        runs = [color for color, _ in groupby(c for c in colors if c)]
        if runs == expected:
            return True
    return False


def main():
    screen = display.Display().screen().root
    log_path = Path("render.log")
    with log_path.open("w") as log, subprocess.Popen(
        [sys.argv[1]], stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT
    ) as client:
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and client.poll() is None:
                if find_stereo_pattern(screen):
                    client.stdin.write(b"\n")
                    client.stdin.flush()
                    if client.wait(10) == 0 and "Submitted stereo color pattern" in log_path.read_text():
                        print("Verified one white bar on teal in the left eye and two on amber in the right")
                        return
                    break
                time.sleep(0.2)
            raise SystemExit(f"Stereo pattern verification failed\n{log_path.read_text()}")
        finally:
            if client.poll() is None:
                client.kill()


if __name__ == "__main__":
    main()
