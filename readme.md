# Pimax Penguin

Pimax Penguin runs the Pimax Dream Air SLAM on Linux. Its NixOS module
packages a Monado OpenXR runtime with four-camera Basalt tracking,
Mercury hand tracking, eye gaze and a room setup tool. The terminal
dashboard shows headset, controller, battery and tracking status.

[Install the NixOS module](integration/readme.md) ·
[Set up the room and controllers](docs/room-setup.md) ·
[Adjust IPD during play](docs/apps.md#fit-the-lenses-to-the-wearer) ·
[Run OpenXR apps and Unreal Editor](docs/apps.md) ·
[Register the SteamVR driver](runtime/readme.md#steamvr)

Earlier builds produced Dream Air lens output on AMD. An RTX 4080 lights
both lenses, and its right lens needs a driver patch that is not yet
confirmed on a headset. [NVIDIA cards](integration/readme.md#nvidia-cards)
The new gaze and room viewers have passed software-rendered OpenXR tests.
Their on-headset checks, SteamVR gameplay and pickup wake are still open.
Use the timed stereo check below for a first session.

## Check the lenses

Connect the headset's USB and DisplayPort cables. Connect DisplayPort
to the GPU that will drive the headset. With the NixOS module installed,
run this from the logged-in desktop session.

```sh
pimax-run --seconds 45 pimax-stereo
```

Look through each lens. The left eye should show teal with one white
bar and the right eye amber with two. Press Enter to exit early. For a
tracked scene, use the OpenXR sample from `openxr-loader`.

```sh
pimax-run --seconds 45 hello_xr -g Vulkan2
```

To check from a source checkout on X11, build the runtime and the stereo
sample, then launch the checkout's copy.

```sh
mkdir -p out
nix-build runtime -A launcher -o out/runtime
nix-build -o out/stereo -E \
  '(import <nixpkgs> {}).callPackage ./display/stereo.nix {}'
bin/pimax-run --seconds 45 ./out/stereo/bin/pimax-stereo
```

The headset scans out at 7104 × 3840. Render scale changes the resolution
of the application views. Apps and room setup use the runtime's default render
scale. Set `XRT_COMPOSITOR_SCALE_PERCENTAGE` before launching to choose another
scale; the launcher preserves that choice for editor and packaged apps alike.

On X11 the launcher wakes the display receiver and prepares the headset output
for direct presentation. On a system with multiple GPUs, set `PIMAX_GPU` to
`amd` or `nvidia` if automatic selection
cannot identify the display connection. [Runtime and GPU options](runtime/readme.md)

If the bridge reports `Panel locked off!!!` and the lenses remain dark,
check the unit's account binding and wake status in Pimax Play on Windows.
Confirm that the headset displays Pimax Home, then repeat the Linux stereo
test. [Pimax black-screen guide](https://support.pimax.com/en/support/solutions/articles/60001649066) ·
[Pimax account and device binding](https://support.pimax.com/en/support/solutions/articles/60001649090-what-should-i-do-if-i-cannot-complete-registration-or-bind-a-device-to-my-pimax-play-account-)

## Inspect one subsystem

Run the USB diagnostics as the desktop user, between runtime sessions.

```sh
bin/pimax-probe --json
bin/pimax-imu --count 2
bin/pimax-panel-status
bin/pimax-calibration
```

The probe lists USB speeds, video nodes, GPUs and display connectors. The
IMU reader prints acceleration in g, angular velocity in degrees/s, the
device clock in microseconds and the host read time in nanoseconds. The
panel tool reads bridge status. The calibration tool prints a summary of
the headset's factory data.

```sh
python3 -B -m unittest discover -s tests
```

[Camera and calibration checks](docs/tracking.md) ·
[Head tracking probe](tracking/readme.md) · [Binocular gaze check](docs/eyes.md) ·
[Display tests](display/readme.md) · [Motion report format](https://github.com/artscout/PiBridge/blob/main/libpibridge-hmd/src/proto.cpp)

## License

Penguin's original code and documentation are available under the
[MIT License](LICENSE). Existing file notices and upstream licenses apply
to third-party code, including upstream lines in patches. See the
[third-party notices](third-party.md). The runtime
fetches its dependencies, optical data and hand-tracking models separately.
