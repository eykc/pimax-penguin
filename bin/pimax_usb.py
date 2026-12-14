"""Inspect access to the Dream Air EyeChip without opening its USB interface."""

import os
from pathlib import Path


def eye_usb_access(sysfs=Path("/sys/bus/usb/devices"), dev=Path("/dev/bus/usb")):
    access = "not detected"
    for vendor in sysfs.glob("*/idVendor"):
        usb = vendor.parent
        try:
            if vendor.read_text().strip() != "2104" or (usb / "idProduct").read_text().strip() != "0561":
                continue
            bus, number = ((usb / key).read_text().strip() for key in ("busnum", "devnum"))
        except FileNotFoundError:
            continue  # Device removed during enumeration.
        except OSError:
            if access == "not detected":
                access = "unknown"
            continue
        if bus.isdecimal() and number.isdecimal():
            node = dev / bus.zfill(3) / number.zfill(3)
            if os.access(node, os.R_OK | os.W_OK):
                return "ready"
            if node.exists():
                access = "needs access"
    return access
