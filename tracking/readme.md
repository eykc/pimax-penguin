# Verify Dream Air head tracking

`pimax-track` locates the OpenXR `VIEW` space relative to `LOCAL` in a
headless session. It requires the full `Monado: Pimax Dream Air` system.
Use the Pimax launcher to select the runtime and its Basalt library.

```sh
runtime=$(nix-build --no-out-link runtime -A launcher)
probe=$(nix-build --no-out-link -E '(import <nixpkgs> {}).callPackage ./tracking {}')
"$runtime/bin/pimax-openxr" "$probe/bin/pimax-track" --seconds 10
```

The duration can be 1–60 seconds. The probe allows another 45 seconds for
runtime startup and teardown. The runtime and system names go to stderr.
The JSON result goes to stdout. Use `hello_xr -g Vulkan2` through the
same launcher to exercise presentation.

## Read the result

The counts show how many pose samples had each OpenXR valid or tracked
flag. `fully_tracked` counts finite poses with all four flags set.
`max_displacement_m` is the largest distance from the first fully tracked
position. `position_delta_m` gives the last minus first tracked position
in LOCAL space, in X/Y/Z order. Zero can describe a stationary headset. With no fully tracked
samples the displacement is `null`. To check scale, translate the
unit a known distance in a straight line and compare against the reported
excursion.

The pinned driver can reuse or predict a pose after a SLAM update.
The probe also reads Monado's `tracking.csv`, which records accepted
Basalt poses with sensor timestamps. It counts distinct measurements in
the observation window and reports their span and final age. Temporary
trajectory files are removed after the run. Two fully tracked OpenXR
samples and two distinct Basalt measurements are required to pass, with
the latest of each in the final second. Exit status is zero on success.
[Driver pose flags](https://gitlab.freedesktop.org/DByte308/monado-p-3-c-extended/-/blob/646158779e4708332a5a206beeabe16f0954c07e/src/xrt/drivers/pimax_p3c/src/device/tracking.rs)
and [SLAM measurements and predictions](https://gitlab.freedesktop.org/DByte308/monado-p-3-c-extended/-/blob/646158779e4708332a5a206beeabe16f0954c07e/src/xrt/auxiliary/tracking/t_tracker_slam.cpp).

## Check a stationary headset

Rest the headset on a fixed support with its tracking cameras unobstructed,
facing a well-lit scene with distinct features. Leave it untouched for the
whole test. Choose a tolerance for the application. For example, this tests
whether 95% of the accepted visual-inertial positions lie within 3 cm of the
starting position over 20 seconds.

```sh
"$runtime/bin/pimax-openxr" \
  "$probe/bin/pimax-track" \
  --seconds 20 --stationary-limit-m 0.03
```

The starting position is the coordinate-wise median of the first second of
accepted measurements. The test checks that they span 80% of the window with
no gap exceeding one second. It also requires fresh OpenXR tracking and zero
watchdog or spontaneous SLAM resets from runtime startup to shutdown. Runtime
diagnostics go to stderr after the stationary test completes. The reported
95th-percentile radius describes typical drift. Use `max_displacement_m` to
inspect isolated OpenXR jumps.

The pinned watchdog examines a 150 ms IMU window. When it detects rest for
at least 400 ms it checks whether the estimated position has moved more
than 20 cm, or has drifted faster than 0.35 m/s. It can reset the estimator
and preserve its last accepted world pose. A stream of fresh poses can
continue across these resets.
