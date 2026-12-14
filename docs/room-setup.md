# Room setup and controllers

From the checkout, run the live utility as the desktop user. It shows the headset connection, controller radio states and battery readings. Press **L** or **R** to pair a controller, **S** for room setup, or **F** to fix a saved room’s floor. Use `--json` for a single machine-readable reading. The monitor also reads the radios with the display off.

```sh
bin/pimax-penguin
```

Leave the dashboard running in a second terminal during a game or Editor VR
Preview. The **Runtime** row shows the local time of the driver's last status
update. It advances about once a second while the driver is publishing.
After three seconds without a new update, the timestamp stays fixed and the
row says **stale**. Redirecting the output or using `--json` gives one snapshot.

Watch the **Room** row for floor recognition. **saved** alone means the map is
on disk. When the runtime supplies live status, **floor applied** means it
used the saved offset on a head pose. At **floor unconfirmed**, look toward
familiar features from your scan. Press **Q** to close just the dashboard.

## Set up the room

Close other VR applications and put on the Dream Air. In a well-lit room, start the guided setup from the utility or run it directly.

```sh
tools/room-setup
```

1. Hold still while the cameras and display start. The terminal prints **Panel ON** when the display bridge enables the OLEDs. The guide starts its timers after that signal. Both eyes show grayscale passthrough and instructions. Controllers are optional.
2. At **Mapping the room**, turn slowly and move your head sideways a little. Include walls and distinctive furniture from overlapping viewpoints. This builds a map for recognition and takes about 30 seconds.
3. Look down as you lower either bare hand and rest it palm-down on the physical floor. Keep the back of your hand in view. Hold while the bar fills, then lift on cue. The viewer estimates the contact surface from the tracked palm and its thickness. No fingertip gesture is required.
4. **Move to the centre** gives you 12 seconds to stand up, walk to your preferred spot and face forward. Look towards features you scanned while the room is recognised. Stand still as the centre bar fills for three seconds. Walking or turning restarts that measurement.
5. **Room saved** means the new floor and forward direction are available to later native OpenXR apps when they recognise the room. The terminal prints your measured head height and estimated area. Ctrl+C cancels setup. The previous room stays selected if setup is interrupted or recognition fails.

### Correct an existing floor

Press **F** in the dashboard or run the following while wearing the headset. Touch the ground on cue, then stand upright and look at previously scanned features. This keeps the saved landmarks, centre, forward direction and play-area dimensions. Restart the VR app after **Room saved**.

```sh
tools/room-setup --floor-only
```

The optional controller method uses the OpenXR grip position. Measure how far that grip origin sits above the floor in the exact pose in which the controller will rest. Pass the measurement in metres and hold the trigger on the grounded controller when prompted. Different grips and orientations have different offsets.

```sh
tools/room-setup --floor-only \
  --controller-contact-height "$grip_height_metres"
```

For a new map, you can use a tape measure if touching the floor is difficult. Measure the centre of a lens above the physical floor. Keep the headset at that height until the mapping prompt appears. Supply the starting height in metres. For example, a measured lens height of 1.50 m gives the following command.

```sh
tools/room-setup --starting-height 1.50
```

The headset starts a fresh SLAM coordinate system for each native OpenXR runtime instance. Once the application requests valid tracked head positions, the matcher compares current camera images with the saved landmarks. After an unsuccessful search the matcher retries when the headset moves to a new viewpoint or pose tracking resumes. The saved calibration stays in place.

Gravity supplies the up direction. The play-area size is an estimate of the visible space. SteamVR owns its Chaperone boundary and standing-space setup. [OpenXR reference spaces](https://registry.khronos.org/OpenXR/specs/1.0/man/html/XrReferenceSpaceType.html) · [Valve tracking spaces](https://github.com/ValveSoftware/openvr/blob/master/docs/Driver_API_Documentation.md#chaperone) · [Room-map implementation](https://github.com/DByte308/p3cExtended/tree/b20c3295b8d7f03504cebcf2771332ec76b2225f/roommap)

The Dream Air alternates visible-light and infrared exposures at 60 Hz in this camera mode. The guide uses the visible-light frames and places each image using the head pose at exposure time. In this mode the guide receives about 30 fresh visible-light images per second. The captions and progress bar sit in their own head-locked OpenXR layer. The compositor presents that layer every display frame, including when the camera image is unchanged. The terminal prints both rates while the guide runs.

The mapper saves visual descriptors, 3D points and room setup locally under `${XDG_CONFIG_HOME:-$HOME/.config}/monado/pimax_p3c/rooms/`. The `room` symlink beside that directory selects the successful scan. The camera images used during setup live in a temporary per-session directory. Automatic recognition releases its camera buffer when it finishes. Both setup and recognition use the factory calibration for the active headset.

## Connect controllers

You can start a game or Unreal Editor with both Pimax SLAM controllers off. Turn on either paired controller at any time. Its first fresh motion report enables the next infrared frame to search for it. Keep the controller in view of the headset cameras to acquire its pose.

After two seconds without fresh reports, Penguin stops searching for that controller. When both are off, the headset keeps listening for them while head and hand tracking continue. The dashboard reports input and battery status separately for each controller. A passive check works between games.

```sh
bin/pimax-pair --check right
```

For a new controller, select **Pair** for its side in the live utility or use the command below. When the pairing window opens, hold **Menu + B** on the right controller or **Menu + Y** on the left for about four seconds. Flashing blue indicates discovery. Green indicates pairing. The tool first checks for a live connection and reports the outcome of the pairing request. [Pimax controller pairing](https://support.pimax.com/en/support/solutions/articles/60001313401-how-to-pair-your-controllers) · [Dream Air radio protocol](https://github.com/laughtt/omarchyvr/blob/482156599811962a3ba05d6fd683ae57ceebb2ab/analysis/controller-activation.md)

```sh
bin/pimax-pair right
```
