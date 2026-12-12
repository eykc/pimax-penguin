"""Discover hidraw interfaces on the Pimax Dream Air main board."""

from contextlib import ExitStack, contextmanager
import errno
import os
from pathlib import Path
import stat
import time


def find_interfaces(numbers, hidraw=Path("/sys/class/hidraw")):
    nodes = {}
    board = None
    for entry in hidraw.glob("hidraw*"):
        try:
            node = entry.resolve(strict=True)
            # Read both IDs on the nearest USB device, never on a parent hub.
            interface = (node / "device").resolve(strict=True).parent
            device = interface.parent
            number = int((interface / "bInterfaceNumber").read_text().strip(), 16)
            if number not in numbers or (device / "idVendor").read_text().strip() != "34a4":
                continue
            if (device / "idProduct").read_text().strip() != "0044":
                continue
        except FileNotFoundError:
            continue  # Non-USB HID or removed during enumeration.
        if number in nodes or (board is not None and board != device):
            raise OSError("ambiguous Dream Air HID interfaces; connect one headset")
        nodes[number] = node
        board = device

    missing = sorted(set(numbers) - nodes.keys())
    if missing:
        raise FileNotFoundError(errno.ENOENT, f"Dream Air 34a4:0044 HID interface(s) {missing} absent from sysfs")
    return nodes


@contextmanager
def open_node(node, access):
    path = Path("/dev") / node.name
    fd = os.open(path, access | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        # Hotplug may recycle the minor. Confirm the original sysfs instance
        # still owns this character device before reading or writing anything.
        opened = os.fstat(fd)
        major, minor = map(int, (node / "dev").read_text().split(":"))
        if not stat.S_ISCHR(opened.st_mode) or opened.st_rdev != os.makedev(major, minor):
            raise OSError(errno.ENODEV, f"{path} changed during discovery")
        yield fd
    finally:
        os.close(fd)


@contextmanager
def open_interfaces(access, timeout=2):
    """Open one board's requested interfaces together across a USB enumeration race."""
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        while True:
            try:
                nodes = find_interfaces(access)
                fds = {n: stack.enter_context(open_node(nodes[n], mode))
                       for n, mode in access.items()}
                break
            except OSError as error:
                stack.close()
                remaining = deadline - time.monotonic()
                # logind may still be assigning the seat ACL to a new hidraw node.
                if error.errno not in (errno.ENOENT, errno.ENODEV, errno.ENXIO, errno.EACCES) or remaining <= 0:
                    raise
                time.sleep(min(0.1, remaining))
        yield fds
