# Run OpenXR applications

From the graphical desktop, use `pimax-run` to launch one application
with Penguin's OpenXR runtime. The headset is the app's until it exits.

`pimax-run` starts the runtime as `monado-service`, a process of its
own, and stops it when the app exits. An app that draws a desktop window
from the process that also drives the lenses can freeze the picture on
NVIDIA cards. [Why](../runtime/readme.md#one-process-or-two)

```sh
pimax-run hello_xr -g Vulkan2
```

The app's sound plays in the headset and its microphone is the
headset's. The speakers use DisplayPort and the microphone uses USB.
When the session starts the headset becomes the default output, so the
desktop volume keys and the headset's volume buttons both change it. To
listen on other headphones, choose them in the desktop's sound settings;
the choice holds for the rest of the session. `pimax-run --audio bt`
starts on connected Bluetooth headphones instead, and on the headset
when none are connected. A graphics card that also
feeds a monitor's speakers lends its audio to the headset for the
session. The earlier settings return when the app exits.

## Fit the lenses to the wearer

Leave the app running under `pimax-run`. In a second terminal, choose
one command. From a checkout, use `out/runtime/bin/pimax-ipd`.

```sh
pimax-ipd --status    # Read the physical lens spacing
pimax-ipd             # Estimate from both eyes and adjust once
pimax-ipd --set 63    # Set a known distance PD in millimetres
```

For automatic fitting, look straight ahead with both eyes open.
The terminal shows the driver's estimate and the physical spacing
reported by the headset. A successful motor adjustment confirms the
spacing only. If you know your distance PD, use `--set` with the
binocular total, for example `--set 64.5`. This works without eye
tracking. Dream Air accepts targets from 58 to 72 mm.

After the physical reading agrees with the target, a small caption such as
**64 mm IPD set** appears below the center of view for 1.5 seconds.
The caption uses the shared OpenXR service. An in-process session
can report the result in the terminal only.

Run `pimax-ipd` again for the next wearer. Each adjustment replaces
the last one. Penguin saves no IPD profile with the wearer or room.
Room setup and launching an app do not trigger a measurement.
The driver reads requests from `$XDG_RUNTIME_DIR/pimax-p3c/settings.json`
and reports spacing in `status.json` beside it. `--set` releases its
temporary override after adjustment. A fixed `PIMAX_IPD_MM` supplied
at launch blocks both adjustment modes until cleared.

## Unreal

From the packaged build directory, pass the game's Linux launcher to
Penguin. Replace `MyGame` with the name from your build.

```sh
pimax-run ./Linux/MyGame.sh
```

For a staged Unreal build, Penguin recognizes the adjacent
`MyGame/Binaries/Linux` directory and runs the game through the host's
`steam-run` with `-vr -vulkan`.

For VR Preview, enable Unreal's OpenXR plugin and launch the Editor
with your project. If your system supplies a `ue` project launcher,
the second form works from the directory containing the project.

```sh
pimax-run UnrealEditor ./MyGame.uproject
```

```sh
pimax-run ue .
```

Project launchers work too. For example, from Presence House:

```sh
pimax-run ./tools/editor
```

Penguin passes the Editor's Play/Stop setting through Unreal's inherited
`UE-CmdLineArgs`, preserving any arguments already there. The project
launcher can start its services and tracking before opening the Editor.

Choose **Play → VR Preview**. Stop exits that preview. Close the Editor
to release the headset for a different app. Enable OpenXR Hand Tracking
and OpenXR Eye Tracker in projects that use those extensions.
[Hand tracking](../runtime/hand-tracking/readme.md) ·
[Eye tracking](eyes.md)

For a saved floor, run room setup once while wearing the headset.
During a subsequent launch, look at features you scanned and check for
**floor applied** in the dashboard. [Room setup](room-setup.md)

## OLED sleep and bounded tests

During attended OpenXR sessions the driver requests panel standby after
180 seconds of stillness and requests wake on headset motion. Tracking and
the application keep running. `PIMAX_SCREEN_OFF_TIMEOUT` sets the idle
time in seconds. Set a separate session deadline for unattended tests,
including headless OpenXR checks that can wake the display.

```sh
pimax-run --seconds 45 hello_xr -g Vulkan2
```

When the app's launcher exits, `pimax-run` ends the whole session, so a
part of the app that hangs while closing cannot block the next launch.

The deadline includes startup. Quit as soon as the check finishes;
confirm the app exited and headset scanout stopped. To stop a launched
session from another terminal, use its systemd scope.

```sh
systemctl --user stop pimax-session.scope
```

To check sleep and wake with a wearer, close other VR apps, rest the
headset on a stable surface and run `pimax-check-panel-sleep`. Wait for
**Pick up the headset**, then lift and turn it. The tool checks the
bridge's panel state and ends the session. Headset motion alone cannot
tell whether someone is wearing it.
