"""Exercise the installed desktop viewer with two in-memory MJPEG streams under Xvfb."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import socket
import subprocess
import sys
from threading import Thread
import time

from PIL import Image


class Source(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/redirect/"):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}{self.path[9:]}")
            self.end_headers()
            return
        if self.path not in ("/eye/left", "/eye/right"):
            self.send_error(404)
            return
        left = self.path.endswith("/left")
        packet = BytesIO()
        Image.new("RGB", (32, 24), "red" if left else "blue").save(packet, format="JPEG")
        data = packet.getvalue()
        length = f"Content-Length: {len(data)}\r\n".encode() if left else b""
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        try:
            while True:
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n" + length + b"\r\n" + data + b"\r\n")
                self.wfile.flush()
                time.sleep(.05)
        except OSError:
            pass

    def log_message(self, *_):
        pass


def check_viewer(program):
    rejected = subprocess.run([program, "--source", "http://provider.invalid"],
                              capture_output=True, text=True, timeout=4)
    assert rejected.returncode and "use HTTPS" in rejected.stderr

    with ThreadingHTTPServer(("127.0.0.1", 0), Source) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        redirected = subprocess.run([program, "--source", f"http://127.0.0.1:{server.server_port}/redirect"],
                                    capture_output=True, text=True, timeout=6)
        assert redirected.returncode and "redirected to another origin" in redirected.stderr
        process = subprocess.Popen([program, "--seconds", "3", "--source",
                                    f"http://127.0.0.1:{server.server_port}"])
        try:
            seen = False
            while process.poll() is None:
                shot = subprocess.check_output(["magick", "import", "-window", "root", "-depth", "8", "ppm:-"])
                with Image.open(BytesIO(shot)) as canvas:
                    # Match two interior pixels a pane-width apart, preserving the wearer’s left/right.
                    for y in range(20, canvas.height, 20):
                        for x in range(0, canvas.width - 320, 32):
                            r, _, b = canvas.getpixel((x, y))
                            r2, _, b2 = canvas.getpixel((x + 320, y))
                            if r > 220 and b < 30 and r2 < 30 and b2 > 220:
                                seen = True
                                break
                        if seen:
                            break
                if seen:
                    break
                time.sleep(.04)
            assert seen, "the two eye streams never appeared in the X11 desktop window"
            assert process.wait(timeout=5) == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            server.shutdown()

    # Keep the port reserved and unlistened so a second process can't race this negative test.
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        result = subprocess.run([program, "--source", f"http://127.0.0.1:{port.getsockname()[1]}"],
                                capture_output=True, text=True, timeout=4)
        assert result.returncode and "no live camera images" in result.stderr


if __name__ == "__main__":
    check_viewer(sys.argv[1])
