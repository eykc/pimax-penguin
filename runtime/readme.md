# Dream Air runtime

The Dream Air SLAM build includes Mercury optical hand tracking. Its offline regression uses a calibrated stereo recording and runs with the headset panels off. [Camera hand tracking and offline check](hand-tracking/readme.md)

With the shared VR profile installed and booted, run one OpenXR application from the graphical session.

```sh
pimax-openxr hello_xr -g Vulkan2
```

To run from a checkout on X11, build the launcher and start the sample with `bin/pimax-run`. [Checkout commands](../readme.md#check-the-lenses)

The NixOS module builds the launcher with the workstation's package set. The launcher sets `XR_RUNTIME_JSON`, `VIT_SYSTEM_LIBRARY_PATH` and `PIMAX_GPU` in the client process. With `pimax-openxr`, Monado runs in-process and the client owns the headset until it exits. When a saved room exists, the driver opens a temporary frame buffer and runs the room matcher at startup. It stops the matcher and releases the buffer after recognition or timeout. Set `PIMAX_ROOMMAP=0` to disable recall for one session. [Room setup](../docs/room-setup.md)

## One process or two

The runtime is built twice from the same source. `pimax-openxr` loads
it into the app. Room setup, the gaze tools and the panel check use that
build. Room setup finds the driver's files by the app's process id.

`pimax-run` uses `pimax-openxr --service` to start `monado-service`
and run the app as its client. On an RTX 4080 the lenses sometimes froze
during level changes while the game continued to submit frames.

For Dream Air in NVIDIA direct mode the service prefers immediate
presentation when supported. This completed 16 level changes under CPU
load in one test. Check the lenses for tearing. To compare with FIFO,
set `XRT_COMPOSITOR_PRESENT_MODE=fifo` before `pimax-run`. An explicit
mode or `XRT_COMPOSITOR_USE_PRESENT_WAIT=1` takes precedence.

The service gives each display image its own presentation semaphore.
It waits for rendering to finish before releasing frame resources.
After one second it logs a warning and waits up to four more seconds.
If the fence still hasn't signaled or the driver returns an error,
the service requests session shutdown. Relaunch to start a new session.

Tracking uses the desktop user's private `XDG_RUNTIME_DIR` (mode 0700).
Basalt reads camera calibration from exclusive 0600 files in a temporary
session directory. Room setup saves its map under the user's configuration
directory for subsequent sessions. Set `PIMAX_ROOMMAP_FRAMES=1` to
request a live frame buffer explicitly.

Room setup launches its passthrough viewer explicitly. The in-process launcher disables the driver's automatic double-tap viewer because that child opens a second headset runtime. `PIMAX_DOUBLE_TAP_PASSTHROUGH=1` explicitly enables the upstream gesture.

The launcher gets the GPU vendor from the connector with the Pimax EDID. Before the headset advertises its EDID, it can select the host's sole PCI graphics vendor. On a mixed-GPU machine with ambiguous routing, specify the GPU wired to the DisplayPort cable.

```sh
pimax-openxr --gpu amd hello_xr -g Vulkan2
pimax-openxr --gpu nvidia hello_xr -g Vulkan2
```

Use `PIMAX_GPU=amd` or `PIMAX_GPU=nvidia` for clients started through another wrapper. An explicit `--gpu` takes priority. In a native X11 session on AMD, the launcher sets `XRT_COMPOSITOR_FORCE_RANDR=1` by default. A graphics client reports an error if the compositor cannot acquire the headset display. Use `XRT_COMPOSITOR_FORCE_RANDR=0` to restore normal compositor selection. Check the runtime's selected builder, headset name and display target when verifying a physical session.

## Controller tracking

The headset radio stays active even when both controllers are off.
The driver registers both OpenXR controllers at startup and uses fresh
radio reports to select which ones to search for on each infrared frame.
An explicit `PIMAX_BLOB_DUMP` keeps the infrared detectors running for
diagnostics. [Connecting controllers](../docs/room-setup.md#connect-controllers)

Each camera keeps the newest pending sample for fast pose tracking and
for the slower search used to recover a lost pose. During overload the
tracker reports how many pending samples it replaced across all cameras
at most once every ten seconds, with a final count at shutdown. These
counts cover controller tracking, separate from headset display frames.

Run the radio timeout, reconnect, worker wake-up and overload tests offline.

```sh
nix-build runtime -A controllerCheck --no-out-link
```

## SteamVR

SteamVR loads the packaged Monado hardware driver into `vrserver`. The driver supplies the full Dream Air, its head tracking and its controller inputs. Valve's compositor drives the display. Quit any running Dream Air OpenXR app before starting SteamVR so it can acquire the headset.

Register the driver once per user while SteamVR is closed. From a source checkout, use the absolute path through `out/runtime` so rebuilding the launcher updates the registered driver. On NixOS, `vrpathreg` needs a compatible Linux loader, such as `nix-ld`.

```sh
vrpathreg="$HOME/.local/share/Steam/steamapps/common/SteamVR/bin/linux64/vrpathreg"
driver="$PWD/out/runtime/share/steamvr-monado"
"$vrpathreg" adddriver \
  "$driver"
"$vrpathreg" show
```

With the shared NixOS profile active, use `driver=/run/current-system/sw/share/steamvr-monado` in those commands. Keep one registration named `monado` per user. When changing from the checkout to the profile, first remove the checkout registration using its original path.

```sh
"$vrpathreg" removedriver \
  "$driver"
```

The same removal command uninstalls the registration. Other external drivers keep their registrations. Valve can open its driver-installed notification after an add. The driver's USB presence check matches the full Dream Air mainboard (`34a4:0044`). It gets the GPU and Basalt defaults from the package, including when launched through the Steam Library. On hybrid systems with ambiguous display routing, set the SteamVR launch option to `PIMAX_GPU=amd %command%` or `PIMAX_GPU=nvidia %command%` for the GPU driving the headset.

For an attended test, open SteamVR and check its headset and controller indicators, tracking and image in the lenses, then quit SteamVR. The `monado:` messages in `~/.local/share/Steam/logs/vrserver.txt` record which headset the driver selected. [Monado SteamVR plugin](https://monado.freedesktop.org/steamvr.html) · [Dream Air direct-display research](https://github.com/laughtt/omarchyvr/blob/main/docs/STEAMVR.md)

For SteamVR games, run **SteamVR menu → Room Setup** if prompted or if the floor is wrong. The driver supplies the tracked poses. SteamVR saves its standing origin and play area in `config/chaperone_info.vrchap` in the Steam library installation. Pimax room setup saves the visual landmarks and floor used by native OpenXR apps. A saved Pimax room does not populate SteamVR's Chaperone calibration.

For Half-Life: Alyx, turn on the paired controllers, start SteamVR and confirm that the headset and both controllers are connected. Install Alyx from your Steam Library and press **Play**, or use these commands separately once the game is installed. Quit SteamVR after playing. [Half-Life: Alyx on Steam](https://store.steampowered.com/app/546560/HalfLife_Alyx/)

```sh
steam -applaunch 250820
```

```sh
steam -applaunch 546560
```

### SteamVR closes immediately on X11

If Steam's Sniper container stops before launching `vrserver`, check Steam's `logs/console-linux.txt`. The error `bwrap: Can't bind mount /tmp/.X11-unix/X0` can occur when the filesystem socket has disappeared but the X server's abstract socket is still listening. For an X11 session on display `:0`, enter the following in **SteamVR → Properties → General → Launch Options**, then start SteamVR from the Library.

```text
DISPLAY=unix/:0 %command%
```

To check the container and GPU from the running Steam client without starting VR, run:

```sh
steam_root="$HOME/.local/share/Steam"
common="$steam_root/steamapps/common"
client="$common/LegacySteamRuntime/steam-runtime/amd64/usr/bin/steam-runtime-launch-client"
"$client" --alongside-steam -- \
  env DISPLAY=unix/:0 \
  "$steam_root/steamrt64/steam-launch-wrapper" -- \
  "$common/SteamLinuxRuntime_sniper/_v2-entry-point" --verb=waitforexitandrun -- \
  vulkaninfo --summary
```

Check that the Vulkan summary lists the GPU driving the headset. Verify presentation separately while wearing the headset. [Valve's X11 socket diagnosis](https://github.com/ValveSoftware/steam-runtime/issues/486) · [Valve's per-game runtime launch options](https://github.com/ValveSoftware/steam-runtime/issues/646)

## Components

For the full Dream Air (K11), the driver sends the mainboard's normal panel-on
request before announcing the refresh rate. The display bridge reports its
final panel state separately. Its `Panel locked off!!!` warning appears at the
default log level. [Windows capture and Linux comparison](https://github.com/laughtt/omarchyvr/blob/main/analysis/windows-linux-command-diff.md)

| Component | Pinned source | Purpose |
| --- | --- | --- |
| Monado | [P3C extended, 6461587](https://gitlab.freedesktop.org/DByte308/monado-p-3-c-extended/-/tree/646158779e4708332a5a206beeabe16f0954c07e) | OpenXR runtime, compositor and HID/camera driver. The builder maps USB `34a4:0044` to the full Dream Air (K11). |
| Basalt | [P3C extended, 709631d](https://gitlab.freedesktop.org/DByte308/basalt-p-3-c-extended/-/tree/709631d77483dc402de5e7bc77f1b8dfed24c6d2) | Loadable visual-inertial tracker, compiled for baseline x86-64. |
| Model data | [pimax-configs, 0a0fdcc](https://gitlab.com/notfranko/pimax-configs/-/tree/0a0fdccc0cd69821dddf7d4a3e8fcc942e45328c) | K11 optical model and controller models. |

The runtime reads factory calibration from the headset and keeps user state under `${XDG_CONFIG_HOME:-$HOME/.config}/monado/pimax_p3c/`. Local display and controller models take priority over the packaged defaults. The host supplies its GPU driver.

Monado's OpenXR library loads inside the application, in service mode
too. The NixOS 26.05 build
loads with glibc 2.42 and the NixOS 26.11 build with glibc 2.44. A
client that supplies glibc 2.40 cannot load either build. Check this
when using Steam or another application container. Checkout builds
use the Nixpkgs selected by `nix-build runtime -A launcher`; use
`-I nixpkgs=/path/to/client-nixpkgs` to select a specific package set.
