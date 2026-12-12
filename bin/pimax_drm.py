"""Read Linux DRM connector and EDID attributes."""

import sys
from pathlib import Path


DRM = Path("/sys/class/drm")
PIMAX_DISPLAY = "PVR:1019"  # Shared with several other Pimax headsets.


def attribute(path):
    try:
        return path.read_text(errors="replace").strip()
    except FileNotFoundError:
        return ""  # Optional attribute or a device that left during the scan.


def edid_id(data):
    base = data[:128]
    if len(base) != 128 or base[:8] != bytes.fromhex("00ffffffffffff00") or sum(base) % 256:
        return None
    packed = int.from_bytes(base[8:10], "big")
    letters = [(packed >> shift) & 31 for shift in (10, 5, 0)]
    if not all(1 <= letter <= 26 for letter in letters):
        return None
    vendor = "".join(chr(64 + letter) for letter in letters)
    product = int.from_bytes(base[10:12], "little")
    return f"{vendor}:{product:04x}"


def drm_inventory(directory=DRM):
    displays = []
    for connector in sorted(directory.iterdir()):
        if not connector.name.startswith("card") or "-" not in connector.name:
            continue
        status = attribute(connector / "status")
        if not status:
            continue
        card = connector.name.split("-", 1)[0]
        driver_link = directory / card / "device/driver"
        driver = driver_link.resolve().name if driver_link.is_symlink() else None
        edid = None
        if status == "connected":
            try:
                edid = edid_id((connector / "edid").read_bytes())
            except FileNotFoundError:
                pass
        displays.append({
            "connector": connector.name,
            "driver": driver,
            "status": status,
            "edid_id": edid,
            "modes": list(dict.fromkeys(attribute(connector / "modes").splitlines())),
        })
    return displays


def pimax_connectors():
    return tuple(row["connector"] for row in drm_inventory() if row["edid_id"] == PIMAX_DISPLAY)


GPU_DRIVERS = {"amdgpu": "amd", "radeon": "amd", "nvidia": "nvidia", "nouveau": "nvidia"}
PCI_VENDORS = {"0x1002": "amd", "0x10de": "nvidia"}


def detect_gpu(directory=DRM, woken=()):
    """Name the GPU wired to the headset. `woken` lists connectors that showed it during a wake."""
    connectors = [row for row in drm_inventory(directory)
                  if row["edid_id"] == PIMAX_DISPLAY or row["connector"] in woken]
    if connectors:
        drivers = {GPU_DRIVERS.get(row["driver"]) for row in connectors}
        if len(drivers) == 1 and None not in drivers:
            return drivers.pop()
    else:
        # Before the headset wakes, a single PCI graphics vendor is unambiguous.
        vendors = {
            attribute(card / "device/vendor")
            for card in directory.glob("card[0-9]*")
            if card.name[4:].isdecimal() and (card / "device/vendor").is_file()
        }
        if len(vendors) == 1:
            gpu = PCI_VENDORS.get(vendors.pop())
            if gpu:
                return gpu
    raise ValueError("cannot determine the headset GPU. Set PIMAX_GPU=amd or PIMAX_GPU=nvidia")


if __name__ == "__main__":
    try:
        print(detect_gpu())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
