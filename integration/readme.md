# NixOS module

The flake exports `nixosModules.default`. Pin Penguin as an input in
your NixOS configuration and add `penguin.nixosModules.default` to
the system's `modules` list. The installed commands and runtime live
in the Nix store. Boot the resulting generation to load the kernel
changes, then reconnect the headset.

Installing the module adds the following to the system.

- Active-seat access to the four mainboard HID interfaces, the display
  bridge status interface and the Tobii EyeChip USB device (`2104:0561`).
- A USB HID quirk that keeps the mainboard streaming while idle. Linux
  accepts one `usbhid.quirks=` parameter. Hosts with existing quirks
  must combine the entries into one comma-separated value.
  [USB polling quirk](https://lists.openwall.net/linux-kernel/2026/12/04/3)
- A kernel backport that marks EDID `PVR:1019` as a non-desktop display
  for leasing. The module checks whether the kernel source already
  contains this quirk. [DRM quirk](https://lkml.iu.edu/hypermail/linux/kernel/2611.1/13110.html)
- The headset utilities, a pinned OpenXR runtime, tracking tools and a
  SteamVR driver. The installed driver can be registered at
  `/run/current-system/sw/share/steamvr-monado`.
  [SteamVR registration](../runtime/readme.md#steamvr)

Room maps and calibration belong to the desktop user. The OpenXR
launcher selects Penguin's runtime for its child process.

## Build cost

The default display backport changes the kernel derivation. Plan for a
kernel build and, on NVIDIA, matching kernel modules. Basalt and the
custom Monado runtime also build on the first install unless a trusted
cache already has those exact outputs. Preview the build on the target
with `nixos-rebuild dry-build`.

If your kernel already marks the Dream Air connector as non-desktop,
set `hardware.pimax.backportDisplayQuirk = false;` to keep your stock
kernel. Check the headset's `non-desktop` property with `drm_info` in a
working session. Wayland direct display needs the compositor to lease
the headset connector.

## NVIDIA cards

An RTX 40-series or older card drives the headset as two display heads.
NVIDIA's open kernel modules then show the left eye's picture in both
lenses. The module lists the fix in `hardware.pimax.nvidiaPatches`. Add
it to your driver's `patchesOpen`, rebuild and restart.
[Upstream fix](https://github.com/NVIDIA/open-gpu-kernel-modules/pull/1401)

An idle headset shows no display, so a host that also has an AMD GPU
cannot tell which card the cable is on. Name it once for every session.

```nix
environment.sessionVariables.PIMAX_GPU = "nvidia";
```

```nix
hardware.nvidia.package = config.boot.kernelPackages.nvidiaPackages.mkDriver {
  # Your driver's version and hashes go here.
  patchesOpen = config.hardware.pimax.nvidiaPatches;
};
```

## Verify after boot

Run these commands from the active desktop session with the headset
connected. The first should include `0x34a4:0x0044:0x400`. The IMU
check should return two JSON reports.

```sh
cat /sys/module/usbhid/parameters/quirks
pimax-probe
pimax-imu --count 2
```

Test each eye with the stereo pattern, then run room setup while wearing
the headset. [Stereo pattern](../readme.md#check-the-lenses) ·
[Room setup](../docs/room-setup.md)
