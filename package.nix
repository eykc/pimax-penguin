{
  lib,
  stdenvNoCC,
  coreutils,
  python3,
  pulseaudio,
  openxr-loader,
  xrandr,
}:

stdenvNoCC.mkDerivation {
  pname = "pimax-penguin";
  version = "0.1.0";
  src = lib.cleanSourceWith {
    src = ./bin;
    filter = path: type: type != "directory" || baseNameOf path != "__pycache__";
  };
  dontBuild = true;
  buildInputs = [ python3 ];
  installPhase = ''
    runHook preInstall
    tools="$out/libexec/pimax-penguin"
    substituteInPlace pimax-x11-run --replace-fail 'XRANDR = "xrandr"' 'XRANDR = "${xrandr}/bin/xrandr"'
    substituteInPlace pimax-audio --replace-fail 'PACTL = "pactl"' 'PACTL = "${lib.getBin pulseaudio}/bin/pactl"'
    substituteInPlace pimax-check-panel-sleep \
      --replace-fail 'STDBUF = "stdbuf"' 'STDBUF = "${coreutils}/bin/stdbuf"' \
      --replace-fail 'HELLO_XR = "hello_xr"' 'HELLO_XR = "${lib.getBin openxr-loader}/bin/hello_xr"'
    commands=(pimax-penguin pimax-check-panel-sleep pimax-probe pimax-imu pimax-calibration pimax-panel-status pimax-wake pimax-x11-run pimax-session pimax-audio pimax-pair)
    install -Dm755 -t "$tools" "''${commands[@]}"
    install -m644 -t "$tools" pimax_hid.py pimax_drm.py pimax_usb.py
    mkdir -p "$out/bin"
    for cmd in "''${commands[@]}"; do
      ln -s "../libexec/pimax-penguin/$cmd" "$out/bin/$cmd"
    done
    runHook postInstall
  '';
  meta = {
    description = "Linux bring-up tools for the Pimax Dream Air headset";
    platforms = lib.platforms.linux;
    mainProgram = "pimax-probe";
  };
}
