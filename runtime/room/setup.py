"""Map the room while wearing the Dream Air. The cameras supply a live view in the headset."""

import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import tomllib


MATCHER = "@matcher@"
VIEWER = "@viewer@"
OPENXR = Path(__file__).resolve().with_name("pimax-openxr")


def phase(path, token, message=None, fraction=None):
    temporary = path.with_suffix(".tmp")
    progress = "" if fraction is None else f"{fraction:.3f}\n"
    temporary.write_text(f"{token}\n{progress}")
    temporary.replace(path)
    if message:
        print(f"pimax-room-setup: {message}", flush=True)


def wait_for_cameras(viewer, rig, frames, head):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        if viewer.poll() is not None:
            raise RuntimeError(f"passthrough exited during startup ({viewer.returncode})")
        if rig.is_file() and frames.exists() and head.exists():
            # Wait until the XR client has queried at least one raw pose.
            with head.open("rb") as stream:
                header = stream.read(16)
            if len(header) == 16 and int.from_bytes(header[8:12], "little") > 1:
                return
        time.sleep(0.1)
    raise RuntimeError("timed out waiting for headset cameras and tracking")


def wait_for_panel(viewer, panel):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if viewer.poll() is not None:
            raise RuntimeError("passthrough closed while waiting for the headset display")
        if panel.exists() and panel.read_text() == "1":
            return
        time.sleep(0.1)
    raise RuntimeError("display bridge did not report Panel ON; check the headset DisplayPort connection")


STEPS = {
    "mapping": "Scan the room slowly. Include familiar furniture and walls.",
    "move": "Move to your preferred centre and face forward. You have 12 seconds.",
    "rise": "Stand up and look towards familiar features. Your saved centre stays in place.",
    "recognising": "Finding the room in your saved landmarks.",
    "aligning": "Face forward and hold still while the centre is measured.",
    "saving": "Saving the measured room.",
}


def run_matcher(arguments, env, status, failure):
    previous = None
    with subprocess.Popen([MATCHER, *arguments], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True) as process:
        try:
            for line in process.stdout:
                words = line.split()
                if len(words) in (2, 3) and words[0] == "guide" and words[1] in STEPS:
                    step = words[1]
                    fraction = float(words[2]) if len(words) == 3 else None
                    phase(status, step, STEPS[step] if step != previous else None, fraction)
                    previous = step
                else:
                    print(line.rstrip(), flush=True)
            if process.wait():
                raise RuntimeError(failure)
        finally:
            if process.poll() is None:
                process.terminate()


def map_room(room, env, common, status):
    run_matcher(["live-build", "--out", room, "--seconds", "30", *common], env, status,
                "room scan failed; try better lighting and more viewpoints")
    keyframes = json.loads((room / "room.json").read_text())["keyframes"]
    if keyframes < 3:
        raise RuntimeError(f"only {keyframes} distinct viewpoints; scan the room from several angles")


def wait_for_contact(viewer, path):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if viewer.poll() is not None:
            raise RuntimeError("passthrough closed before the floor was confirmed")
        if path.is_file():
            return
        time.sleep(0.02)
    raise RuntimeError("no tracked floor contact was confirmed before timeout")


@contextmanager
def scan(room, runtime_dir, scratch, args):
    head, frames, status = (scratch / name for name in ("head", "frames", "status"))
    panel = scratch / "panel"
    use_controller = args.controller_contact_height is not None
    env = dict(os.environ, PIMAX_ROOM_SETUP_GUIDE="1", PIMAX_ROOMMAP="0", PIMAX_ROOMMAP_FRAMES="1", PIMAX_ANCHOR="1",
               PIMAX_ANCHOR_HEAD_FILE=str(head), PIMAX_ROOMMAP_FRAMES_FILE=str(frames),
               PIMAX_ANCHOR_FILE=str(scratch / "offset"), PIMAX_DOUBLE_TAP_PASSTHROUGH="0",
               PIMAX_PASSTHROUGH="1", OXR_DISABLE_QUAD_VIEWS="1", PIMAX_PANEL_READY_FILE=str(panel),
               PIMAX_CONSTELLATION="1" if use_controller else "0",
               PIMAX_HAND_TRACKING="1" if not use_controller and args.starting_height is None else "0")
    env.setdefault("XRT_COMPOSITOR_COMPUTE", "0")
    env.setdefault("XRT_COMPOSITOR_SCALE_PERCENTAGE", "40")
    phase(status, "starting", "Hold the headset at its starting height until tracking is ready.")
    contact = scratch / "contact.json"
    viewer_args = [OPENXR, VIEWER, "--no-overlay", "--status-file", status]
    if args.starting_height is None:
        viewer_args.extend(["--floor-sample", contact])
    if use_controller:
        # A floor contact needs a current optical fix for the controller.
        env["CONSTELLATION_TRACKED_GRACE_S"] = "0"
        viewer_args.extend(["--controller-contact-height", str(args.controller_contact_height)])
    viewer = subprocess.Popen(viewer_args, env=env)
    rig = runtime_dir / "pimax-p3c" / f"room-rig-{viewer.pid}.json"
    try:
        wait_for_cameras(viewer, rig, frames, head)
        phase(status, "starting", "Cameras ready. Waiting for the display bridge to turn on the headset panels.")
        wait_for_panel(viewer, panel)
        print("pimax-room-setup: Panel ON. Starting the in-headset guide.", flush=True)
        common = ["--calib", rig, "--frames", frames, "--ring", head]
        if not args.floor_only:
            map_room(room, env, common, status)
        if args.starting_height is None:
            if args.controller_contact_height is None:
                phase(status, "touch", "Lower either bare palm flat onto the floor. Hold, then lift on cue.")
            else:
                phase(status, "controller", "Rest the controller in its measured pose and hold its trigger.")
            wait_for_contact(viewer, contact)
            floor = ["--contact", contact]
        else:
            floor = ["--floor", str(-args.starting_height)]
        if args.floor_only:
            floor.append("--keep-layout")
        # Start capture immediately. It resolves the time-stamped floor contact
        # before giving the wearer time to stand and move.
        run_matcher(["setup", "capture", "--map", room, "--pid", str(viewer.pid),
                     "--seconds", "20", "--move-seconds", "12", "--stand-seconds",
                     "0" if args.floor_only else "3", "--min-frames", "5", *common, *floor],
                    env, status, "room alignment failed; see the matcher output above")
        with (room / "room-setup.toml").open("rb") as stream:
            setup = tomllib.load(stream)
        yield setup
        phase(status, "saved", "Room saved. The headset view will close.")
        time.sleep(2)
    except (OSError, RuntimeError, subprocess.CalledProcessError):
        phase(status, "failed", "Room setup did not finish. The previous room is still selected.")
        time.sleep(2)
        raise
    finally:
        viewer.terminate()
        # Drop the names of the camera and pose buffers before waiting for USB teardown.
        # The driver can finish using its already-open descriptors.
        frames.unlink(missing_ok=True)
        head.unlink(missing_ok=True)
        try:
            viewer.wait(timeout=3)
        except subprocess.TimeoutExpired:
            viewer.kill()
            viewer.wait()


def main():
    parser = argparse.ArgumentParser(prog="pimax-room-setup", description=__doc__)
    parser.add_argument("--floor-only", action="store_true", help="correct the selected room's floor using its existing map")
    method = parser.add_mutually_exclusive_group()
    method.add_argument("--starting-height", type=float, metavar="METRES",
                        help="set a new map's floor from measured starting lens height instead of touching the floor")
    method.add_argument("--controller-contact-height", type=float, metavar="METRES",
                        help="touch with a controller instead of a palm; measured grip-origin height in its resting pose")
    args = parser.parse_args()
    for height in (args.starting_height, args.controller_contact_height):
        if height is not None and (not math.isfinite(height) or height < 0):
            parser.error("height must be a finite, nonnegative measurement in metres")
    if args.controller_contact_height is not None and args.controller_contact_height > 0.30:
        parser.error("controller grip-origin height must be at most 0.30 metres")
    if args.floor_only and args.starting_height is not None:
        parser.error("--starting-height refers to the first frame of a new map")
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    if not runtime_dir.is_absolute():
        parser.error("XDG_RUNTIME_DIR must name an absolute directory")
    meta = runtime_dir.lstat()
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or stat.S_IMODE(meta.st_mode) != 0o700:
        parser.error("XDG_RUNTIME_DIR must be owned by the session user with mode 0700")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "monado/pimax_p3c"
    previous = (config / "room").resolve() if args.floor_only else None
    if previous is not None and not (previous / "room-setup.toml").is_file():
        parser.error("no saved room to adjust; run full room setup first")
    rooms = config / "rooms"
    rooms.mkdir(parents=True, exist_ok=True)
    room = Path(tempfile.mkdtemp(prefix="scan-", dir=rooms))
    try:
        if previous is not None:
            for name in ("map.bin", "room.json", "room-setup.toml"):
                shutil.copyfile(previous / name, room / name)
        with tempfile.TemporaryDirectory(prefix="pimax-room-setup-", dir=runtime_dir) as scratch:
            with scan(room, runtime_dir, Path(scratch), args) as setup:
                # Publish the map and its matching floor as a unit, after both operations succeed.
                select = room / ".select"
                select.symlink_to(room.relative_to(config))
                select.replace(config / "room")
                width, depth = setup["play_area"]
                print(f"Head height {setup['head_m']:.2f} m at alignment. "
                      f"Estimated play area {width:.1f} × {depth:.1f} m. Saved {room}.", flush=True)
    finally:
        if (config / "room").resolve() != room:
            shutil.rmtree(room)


if __name__ == "__main__":
    def terminate(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as error:
        sys.exit(f"pimax-room-setup: {error}")
