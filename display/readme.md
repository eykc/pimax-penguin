# Dream Air display patterns

Use `pimax-stereo` to check the OpenXR direct-display path. It fills each
eye's viewport with a steady color and draws white markers at the center.
Turn your head or leave the controllers off and the markers stay in view.
The submission message records a successful two-view OpenXR frame. Verify
teal and one bar through the left lens, amber and two through the right.
The packaged pattern itself stops within 45 seconds, including startup.
[Start the direct-display test](../readme.md#check-the-lenses)

For an offline check, `nix-build --no-out-link display/test-stereo.nix`
renders through Monado with a simulated headset and reads back the pixels
from a private virtual X server. The client uses the Khronos Vulkan2 sample
for session and swapchain management. [Khronos OpenXR samples](https://github.com/KhronosGroup/OpenXR-SDK-Source/tree/release-1.1.54/src/tests/hello_xr)

## X11 extended desktop

Build the pattern tool from the repository root. Run it in the workstation's
native X11 session while the headset is awake and its separate display is active.

```sh
pattern=$(nix-build --no-out-link -E \
  '(import <nixpkgs> {}).callPackage ./display/package.nix {}')
"$pattern/bin/pimax-pattern" --seconds 5
```

The tool matches a checksummed PVR:1019 base EDID and a 7104×3840 active
mode. It requires a separate desktop output, checks for overlapping outputs
and refuses to draw on the primary display. A temporary window covers the
headset rectangle. Its left half has one dim blue bar and its right half
has two dim amber bars.

On success, the JSON records the geometry that X11 actually mapped, the
connector, and the refresh rate computed from the active mode timings.
Lens observation verifies whether the headset actually emitted the two
patterns. Run the automated checks against a private virtual X server with
`nix-build --no-out-link display/test.nix`.
