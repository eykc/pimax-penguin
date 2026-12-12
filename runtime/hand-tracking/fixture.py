"""Make a rectified stereo test image from the first synchronized HOT3D Quest 3 pair."""

import io
import json
from pathlib import Path
import struct
import sys

import numpy as np
from PIL import Image


def unit(vector):
    return vector / np.linalg.norm(vector)


def camera_basis(camera):
    w, x, y, z = camera["T_Device_Camera"]["quaternion_wxyz"]
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + 2 * (w * skew + skew @ skew)


def rectify(image, rays, parameters):
    """Project rays through the factory Fisheye624 model and sample the source."""
    fx, fy, cx, cy, *distortion = parameters
    x, y, z = rays.transpose(2, 0, 1)
    rho = np.hypot(x, y)
    theta = np.arctan2(rho, z)
    radial = sum(k * theta ** (2 * i) for i, k in enumerate(distortion[:6], 1))
    scale = theta * (1 + radial) / np.maximum(rho, 1e-12)
    a, b = x * scale, y * scale
    r2 = a * a + b * b
    p0, p1, s0, s1, s2, s3 = distortion[6:]
    u = a + (2 * a * a + r2) * p0 + 2 * a * b * p1 + s0 * r2 + s1 * r2**2
    v = b + (2 * b * b + r2) * p1 + 2 * a * b * p0 + s2 * r2 + s3 * r2**2
    ix = np.rint(fx * u + cx).astype(int)
    iy = np.rint(fy * v + cy).astype(int)
    valid = (z > 0) & (ix >= 0) & (ix < image.shape[1]) & (iy >= 0) & (iy < image.shape[0])
    result = np.zeros(z.shape, dtype=np.uint8)
    result[valid] = image[iy[valid], ix[valid]]
    return result


def main(recording, calibration):
    cams = json.loads(Path(calibration).read_text())
    rotations = [camera_basis(cam) for cam in cams]
    positions = np.array([cam["T_Device_Camera"]["translation_xyz"] for cam in cams])
    baseline = positions[1] - positions[0]
    right = unit(baseline)
    down = unit(np.cross(rotations[0][:, 2] + rotations[1][:, 2], right))
    forward = np.cross(right, down)

    width, height, focal = 640, 480, 300
    cx, cy = (width - 1) / 2, (height - 1) / 2
    v, u = np.mgrid[:height, :width]
    rays = np.stack([(u - cx) / focal, (v - cy) / focal, np.ones_like(u)], axis=-1)
    device_rays = rays @ np.stack([right, down, forward])

    # The pinned VRS sample stores these two JPEGs in uncompressed records.
    # Verify the record timestamp and stream instances before using that pair.
    data = Path(recording).read_bytes()
    views = []
    for i, (start, end) in enumerate([(7851, 230525), (230649, 451074)]):
        timestamp, stream = struct.unpack_from("<dH", data, start - 108)
        assert (timestamp, stream) == (43124.4, i + 1)
        image = np.asarray(Image.open(io.BytesIO(data[start:end])))
        views.append(rectify(image, device_rays @ rotations[i], cams[i]["projectionParams"]))
    Image.fromarray(np.hstack(views)).save("stereo.png")

    intrinsic = np.array([[focal, 0, cx], [0, focal, cy], [0, 0, 1]])
    distance = float(np.linalg.norm(baseline))
    essential = np.array([[0, 0, 0], [0, 0, distance], [0, -distance, 0]])
    inv = np.linalg.inv(intrinsic)
    stereo = {
        "rotation": np.eye(3).ravel().tolist(),
        "translation": [-distance, 0, 0],
        "essential": essential.ravel().tolist(),
        "fundamental": (inv.T @ essential @ inv).ravel().tolist(),
    }
    cameras = [{
        "name": cam["label"],
        "model": "pinhole_radtan5",
        "intrinsics": dict(fx=focal, fy=focal, cx=cx, cy=cy),
        "distortion": dict.fromkeys(["k1", "k2", "p1", "p2", "k3"], 0),
        "resolution": dict(width=width, height=height),
    } for cam in cams]
    Path("stereo.json").write_text(json.dumps({
        "metadata": {"version": 2}, "cameras": cameras, "opencv_stereo_calibrate": stereo,
    }))


if __name__ == "__main__":
    main(*sys.argv[1:])
