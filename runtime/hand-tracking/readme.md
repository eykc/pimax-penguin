# Dream Air camera hand tracking

On the Dream Air SLAM (K11), the runtime feeds the two front cameras’ visible-light exposures to Monado’s Mercury tracker. It reads each headset’s factory KB4 intrinsics, stereo baseline and camera-to-head pose. Camera 0 is upside down and camera 1 is upright. Monado attaches the hand tracker to the SLAM head pose and publishes the left and right unobstructed hand sources through `XR_EXT_hand_tracking`. The Pimax controllers keep their own roles. [Monado Mercury](https://monado.freedesktop.org/handtracking/) · [K11 camera orientation measurements](https://github.com/laughtt/omarchyvr/blob/482156599811962a3ba05d6fd683ae57ceebb2ab/analysis/research/hand-tracking-results.md#L59-L76)

The runtime enables hands when SLAM, calibrated K11 cameras and the Mercury models are available. Set `PIMAX_HAND_TRACKING=0` to turn camera hands off for a session. The Nix build fetches the two ONNX weights directly from their publisher and verifies their SHA-256 digests. [Pinned model source](https://gitlab.freedesktop.org/monado/utilities/hand-tracking-models/-/tree/37a8a81bc8f433ac6cbdf2471909d2bac74beca1)

## Offline inference check

Run the following from the repository root.

```sh
nix-build runtime -A handTrackingCheck \
  --out-link out/hand-tracking-check
cat out/hand-tracking-check/result
```

The check uses the first synchronized stereo pair in Meta’s public HOT3D Quest 3 recording and its factory camera models. It rectifies the images into a shared pinhole-camera coordinate system, repeats the pair through tracker acquisition, then feeds black frames. A pass requires both hands to report 26 finite joints with tracked positions, tracked orientations and positive radii, followed by both hands becoming inactive. The check runs on the CPU without an OpenXR session or access to the headset. It measures inference and loss of tracking on the recorded pair. Testing live K11 camera geometry and the game’s hand interactions requires a wearer. [HOT3D recording and calibration](https://github.com/facebookresearch/hot3d/tree/2aaf8d1c265feba21f2d05610188983481b13b23/hot3d/data_loaders/tests/data_sample/Quest3/P0002_273c2819)
