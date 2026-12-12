"""Preview an eye-image provider's two MJPEG feeds on the desktop."""

import argparse
from http.client import HTTPException, parse_headers
from io import BytesIO
from ipaddress import ip_address
import os
import sys
from threading import Event, Thread
import time
import tkinter as tk
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from PIL import Image, ImageOps


MAX_JPEG = 4 * 1024 * 1024
PANE = (320, 240)


def provider_origin(address):
    url = urlsplit(address)
    if url.scheme not in ("https", "http") or not url.hostname or url.username is not None:
        raise ValueError("expected an HTTP or HTTPS eye-image provider without credentials")
    if url.scheme == "http" and url.hostname != "localhost":
        try:
            local = ip_address(url.hostname).is_loopback
        except ValueError:
            local = False
        if not local:
            raise ValueError("use HTTPS for an eye-image provider outside loopback")
    port = url.port
    if port is None:
        port = 443 if url.scheme == "https" else 80
    return url.scheme, url.hostname, port


class ProviderRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if provider_origin(newurl) != provider_origin(req.full_url):
            raise ValueError("eye-image provider redirected to another origin")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def images(response):
    boundary = response.headers.get_boundary()
    if response.headers.get_content_type() != "multipart/x-mixed-replace" or not boundary:
        raise ValueError("expected a multipart MJPEG stream")
    marker = b"--" + boundary.encode("ascii")
    line = response.readline(1024)
    while line in (b"\n", b"\r\n"):
        line = response.readline(1024)
    while line.rstrip(b"\r\n") == marker:
        headers = parse_headers(response)
        length = headers.get("Content-Length")
        if length is None:
            # Multipart senders can delimit JPEGs with a boundary alone.
            data = bytearray()
            while True:
                line = response.readline(MAX_JPEG + 1 - len(data))
                if not line or len(data) + len(line) > MAX_JPEG:
                    raise ValueError("truncated or oversized camera frame")
                if line.rstrip(b"\r\n") in (marker, marker + b"--"):
                    break
                data.extend(line)
        else:
            size = int(length)
            if not 0 < size <= MAX_JPEG:
                raise ValueError("invalid camera frame size")
            data = response.read(size)
            if len(data) != size:
                raise ValueError("truncated camera frame")
            line = response.readline(1024)
            if line in (b"\n", b"\r\n"):
                line = response.readline(1024)
        with Image.open(BytesIO(data), formats=("JPEG",)) as frame:
            if frame.width * frame.height > 4_000_000:
                raise ValueError("oversized eye image")
            yield ImageOps.contain(frame.convert("RGB"), PANE)


class Camera(Thread):
    def __init__(self, side, source):
        super().__init__(daemon=True)
        self.side = side
        self.url = f"{source}/eye/{side}"
        self.ready = Event()
        self.latest = None
        self.error = None

    def run(self):
        try:
            with build_opener(ProxyHandler({}), ProviderRedirect()).open(self.url, timeout=3) as response:
                for frame in images(response):
                    self.latest = time.monotonic(), frame
                    self.ready.set()
            self.error = "stream ended"
        except (OSError, HTTPException, ValueError, Image.DecompressionBombError) as exc:
            self.error = str(exc)
        finally:
            self.ready.set()


def preview(cameras, seconds):
    window = tk.Tk()
    window.title("Pimax Penguin · Eye cameras")
    window.resizable(False, False)
    window.bind("<Escape>", lambda _: window.destroy())
    window.bind("q", lambda _: window.destroy())
    panes = []
    for i, camera in enumerate(cameras):
        tk.Label(window, text=camera.side.capitalize() + " eye").grid(row=0, column=i)
        pane = tk.Canvas(window, width=PANE[0], height=PANE[1], bg="black", highlightthickness=0)
        pane.grid(row=1, column=i)
        panes.append(pane)
    shown = [None, None]

    def refresh():
        for i, (camera, pane) in enumerate(zip(cameras, panes)):
            latest = camera.latest
            if camera.error or not latest or time.monotonic() - latest[0] > 2:
                state = camera.error or "Waiting for frames"
                if shown[i] != state:
                    pane.delete("all")
                    pane.create_text(160, 120, text=state, fill="white", width=295)
                    pane.photo = None
                    shown[i] = state
            elif shown[i] != latest[0]:
                timestamp, image = latest
                # Tk's PPM reader takes bytes in memory and needs no temporary image file.
                ppm = f"P6\n{image.width} {image.height}\n255\n".encode() + image.tobytes()
                photo = tk.PhotoImage(data=ppm, format="PPM")
                pane.delete("all")
                pane.create_image(160, 120, image=photo)
                pane.photo = photo
                shown[i] = timestamp
        window.after(33, refresh)

    refresh()
    window.after(seconds * 1000, window.destroy)
    window.mainloop()


def main():
    parser = argparse.ArgumentParser(prog="pimax-eye-cameras", description=__doc__)
    parser.add_argument("--source", default=os.environ.get("PIMAX_EYE_IMAGE_URL", "http://127.0.0.1:5555"),
                        help="MJPEG provider base URL; defaults to http://127.0.0.1:5555")
    parser.add_argument("--seconds", type=int, default=45, help="desktop preview duration (default 45 seconds)")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 86400:
        parser.error("--seconds must be in the range 1–86400")
    try:
        provider_origin(args.source)
        url = urlsplit(args.source)
        if url.query or url.fragment:
            raise ValueError("expected a base URL without a query or fragment")
    except ValueError as exc:
        parser.error(str(exc))
    cameras = [Camera(side, args.source.rstrip("/")) for side in ("left", "right")]
    for camera in cameras:
        camera.start()
    deadline = time.monotonic() + 4
    for camera in cameras:
        camera.ready.wait(max(0, deadline - time.monotonic()))
    if not any(camera.latest for camera in cameras):
        for camera in cameras:
            print(f"{camera.side} eye: {camera.error or 'no image received'}", file=sys.stderr)
        sys.exit("pimax-eye-cameras: no live camera images. Start a compatible eye-image provider.")
    try:
        preview(cameras, args.seconds)
    except tk.TclError as exc:
        sys.exit(f"pimax-eye-cameras: cannot open desktop preview: {exc}")
    if not all(camera.latest for camera in cameras):
        sys.exit("pimax-eye-cameras: only one eye supplied images")


if __name__ == "__main__":
    main()
