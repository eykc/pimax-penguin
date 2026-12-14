# Dream Air eye tracking

From the checkout, close other VR applications, put on the headset, and start the gaze check. The live dashboard also opens it with **E**.

```sh
out/runtime/bin/pimax-eye
```

Look left, right, up and down across the reference squares while keeping your head steady. Both eyes show a dim blue field and five reference squares. A brighter square follows the measured gaze. The timer starts when the display bridge reports Panel ON. After 12 visible seconds the terminal reports the number of fully tracked frames and the horizontal and vertical excursion. The check passes after ten fully tracked frames and four degrees of movement on each axis. The external session limit is 45 seconds including startup.

The desktop dashboard shows the EyeChip USB permission, the number of eyes detected and gaze angles while a compatible app uses the tracker. Press **I** for a desktop camera preview with a compatible eye-image provider. The native driver supplies gaze measurements. The video preview needs separate left and right MJPEG streams. [Desktop eye cameras](../runtime/eye-camera/readme.md)

If the bright square moves but misses the point you are looking at, fit the headset comfortably and press **C** in the dashboard or run personal calibration directly.

```sh
out/runtime/bin/pimax-eye --calibrate
```

Follow each of the 15 targets with your eyes until it moves. The fitter uses the median of at least ten samples per target. It reserves the centre target for validation and checks the error across all targets. A successful fit saves six correction coefficients under `${XDG_CONFIG_HOME:-$HOME/.config}/monado/pimax_p3c/calibration/<headset-serial>.gaze`. Failed or interrupted runs preserve the previous fit. The sample file is anonymous and closes at session exit. Native applications pick up the saved correction on their next start. An explicit `PIMAX_EYE_CALIB` overrides it.

The terminal dashboard reports whether a live application is requesting the EyeChip, whether the chip is sending data, and whether those data contain gaze. When available it shows head-relative yaw and pitch in degrees and the number of eyes with a valid measured direction. The latter comes from the two individual channels. The combined gaze stream is separate. EyeChip USB, the headset mainboard, and the display bridge are distinct devices. The shared NixOS profile grants the active seat access to the Tobii USB device `2104:0561`. If the native driver logs an access-denied error, install the profile and reconnect the headset.

`pimax-ipd --status` shows the physical distance between the headset lenses. The mainboard can report that spacing while the eye tracker is unavailable. When the runtime is waiting for EyeChip, the command also checks whether the USB device is visible and whether your account has read/write access. If access is denied, automatic IPD stops before sending an adjustment request. If USB is accessible and the runtime keeps waiting, check the driver log for an interface-claim error.

The OpenXR binding is `/user/eyes_ext/input/gaze_ext/pose`. A fresh chip direction and a tracked SLAM head centre produce the ray. The driver publishes both position and orientation as valid and tracked together. Losing either clears the gaze pose; looking straight ahead with an empty headset cannot select an object. This is the binocular interaction ray used for targeting. An app must separately implement pinch input and object selection. [Khronos gaze specification](https://registry.khronos.org/OpenXR/specs/1.1-khr/html/xrspec.html#XR_EXT_eye_gaze_interaction)

[Dream Air wire-format observations](https://github.com/laughtt/omarchyvr/blob/main/analysis/eye-gaze-full.md) · [Penguin gaze viewer](../runtime/eye/gaze-view.c) · [Personal calibration fit](../runtime/eye/gaze.py)
