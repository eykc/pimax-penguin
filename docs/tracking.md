# Dream Air SLAM cameras

The headset's `34a4:0014 PimaxSensor` USB 3 device presents four
tracking cameras in one UVC video stream. Use `pimax-probe` to find its
video nodes. Choose the node with `Video Capture` under `Device Caps`
in `v4l2-ctl --device /dev/videoN --all`.

## Verify the camera stream

Set `camera` to the capture node. While the headset is awake, read eight
frames directly to `/dev/null`.

```sh
camera=/dev/videoN
v4l2-ctl --device "$camera" \
  --list-formats-ext --get-fmt-video --get-parm
timeout 6 v4l2-ctl --device "$camera" --stream-mmap=4 \
  --stream-count=8 --stream-to=/dev/null --verbose
```

The stream advertises YUYV 1280 × 832 with a 2560-byte stride. Each
frame packs four 640 × 480 grayscale tiles into the UVC buffer.
Interpret each row as 2560 separate bytes and read tile offsets from
the metadata. At 60 Hz, tracking exposures (`0x86`) alternate with
controller-LED exposures (`0x06`), yielding about 30 tracking frames
per second. Check the embedded frame counter for gaps.
[Dream Air frame layout](https://github.com/laughtt/omarchyvr/blob/482156599811962a3ba05d6fd683ae57ceebb2ab/rust/pimax-cam/src/frame.rs)

## Read factory calibration

Stop other headset applications and run `pimax-calibration` as the
desktop user. The command reads the factory document on HID interface
0 and reports camera dimensions and timing. Each camera has distortion
terms and a rig transform. The IMU calibration includes its extrinsic
transform, bias vectors and camera clock offset.

Use `--output FILE` to export the XML into a private directory. The
factory document contains the unit identifier and belongs to the
headset owner. [Factory calibration format](https://github.com/laughtt/omarchyvr/blob/482156599811962a3ba05d6fd683ae57ceebb2ab/rust/pimax-proto/src/calib.rs)

## Check head tracking

The tracking probe measures valid and tracked OpenXR head poses and
counts fresh Basalt measurements. To check physical scale, move the
headset a measured distance in a straight line and compare it with the
reported displacement. [Run the head tracking probe](../tracking/readme.md)
