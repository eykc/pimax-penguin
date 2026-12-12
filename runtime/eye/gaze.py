"""Check the OpenXR gaze ray, or fit and save a personal Dream Air calibration."""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import re
import stat
import statistics
import subprocess
import sys
import tempfile
import time

IDENTITY = (1, 0, 0, 0, 1, 0)
TARGETS = [(yaw, pitch) for pitch in (15, 0, -15) for yaw in (-25, -12, 0, 12, 25)]


def angles(row):
    x, y, z = (float(row["gaze_" + axis]) for axis in "xyz")
    if not all(math.isfinite(v) for v in (x, y, z)) or z >= 0:
        raise ValueError("invalid forward gaze ray")
    return math.degrees(math.atan2(x, -z)), math.degrees(math.atan2(y, math.hypot(x, z)))


def affine_fit(points, targets):
    # Centre the observations before solving the two slope coefficients.
    u, v = zip(*points)
    cu, cv, ct = map(statistics.mean, (u, v, targets))
    du = [x - cu for x in u]
    dv = [y - cv for y in v]
    dt = [t - ct for t in targets]
    dot = math.sumprod
    uu, vv, uv = dot(du, du), dot(dv, dv), dot(du, dv)
    det = uu * vv - uv * uv
    if det <= 1e-8 * uu * vv:
        raise ValueError("gaze targets do not span both axes")
    ut, vt = dot(du, dt), dot(dv, dt)
    a, b = (vv * ut - uv * vt) / det, (uu * vt - uv * ut) / det
    return a, b, ct - a * cu - b * cv


def fit(stream):
    groups = [[] for _ in TARGETS]
    for row in csv.DictReader(stream):
        i = int(row["target"])
        target = float(row["target_yaw_deg"]), float(row["target_pitch_deg"])
        if not 0 <= i < len(groups) or target != TARGETS[i]:
            raise ValueError("unrecognised gaze target")
        groups[i].append(angles(row))
    if min(map(len, groups)) < 10:
        raise ValueError("too few fully tracked samples per target")
    observed = []
    for group in groups:
        x, y = zip(*group)
        observed.append((statistics.median(x), statistics.median(y)))
    # The centre target is observed between the top and bottom rows. Hold it out
    # to catch an apparent fit whose centre is wrong.
    centre = TARGETS.index((0, 0))
    rows = observed[:centre] + observed[centre + 1:]
    targets = TARGETS[:centre] + TARGETS[centre + 1:]
    yaw, pitch = (affine_fit(rows, axis) for axis in zip(*targets))
    errors = [math.hypot(math.sumprod(yaw, (x, y, 1)) - target[0],
                         math.sumprod(pitch, (x, y, 1)) - target[1])
              for (x, y), target in zip(observed, TARGETS)]
    if not all(math.isfinite(e) for e in errors) or statistics.mean(errors) > 3 or max(errors) > 6 or errors[centre] > 3:
        raise ValueError("gaze did not follow the targets closely enough")
    return (*yaw, *pitch), statistics.mean(errors)


def destination(status_file, started):
    state = json.loads(status_file.read_text())
    serial = state.get("serial")
    if (state.get("model") != "DreamAir" or not isinstance(serial, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", serial)
            or not started <= state["updated_unix_ms"] / 1000 <= time.time()
            or state["eye_tracking"]["calib"] != list(IDENTITY)):
        raise ValueError("could not confirm this headset and raw calibration session")
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "monado/pimax_p3c/calibration" / f"{serial}.gaze"


def save(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        try:
            f.write(",".join(format(n, ".9g") for n in values) + "\n")
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def runtime_directory():
    path = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    if path.is_absolute():
        info = path.lstat()
        if info.st_uid == os.getuid() and info.st_mode == (stat.S_IFDIR | 0o700):
            return path
    raise ValueError("XDG_RUNTIME_DIR must be your private desktop runtime directory (0700)")


def main():
    parser = argparse.ArgumentParser(prog="pimax-eye", description=__doc__)
    parser.add_argument("--calibrate", action="store_true", help="follow 15 targets and save the fit for this headset")
    args = parser.parse_args()
    run_dir = runtime_directory()
    with tempfile.TemporaryDirectory(prefix="pimax-eye-", dir=run_dir) as session:
        os.environ["PIMAX_PANEL_READY_FILE"] = str(Path(session) / "panel")
        return observe(args.calibrate, run_dir)


def observe(calibrate, run_dir):
    run = [os.environ["PIMAX_EYE_OPENXR"], str(Path(__file__).with_name("gaze-view"))]
    if not calibrate:
        print("Wear the headset. Look left, right, up and down with your head still. "
              "The bright square follows your gaze for 12 seconds.", flush=True)
        return subprocess.run([*run, "--live"]).returncode
    print("Follow the bright square with your eyes. Hold each point until it moves.", flush=True)
    started = time.time()
    # Unlinked from creation, including when the session is interrupted.
    with tempfile.TemporaryFile("w+", dir=run_dir) as samples:
        env = dict(os.environ, PIMAX_EYE_CALIB="1,0,0,0,1,0")
        points = [f"{yaw},{pitch}" for yaw, pitch in TARGETS]
        fd = samples.fileno()
        result = subprocess.run([*run, "--record-fd", str(fd), *points], pass_fds=(fd,), env=env)
        if result.returncode:
            return result.returncode
        samples.seek(0)
        coefficients, mean_error = fit(samples)
    path = destination(run_dir / "pimax-p3c/status.json", started)
    save(path, coefficients)
    print(f"Saved {path}. Mean target error {mean_error:.1f} degrees. Start a new app to use it.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f"pimax-eye: {error}")
