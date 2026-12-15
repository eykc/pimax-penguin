{
  system ? builtins.currentSystem,
  # The runtime is loaded into its client and must use a compatible libc.
  pkgs ? import <nixpkgs> { inherit system; },
}:

let
  inherit (pkgs) lib;
  hands = import ./hand-tracking { inherit pkgs; };
  eyes = import ./eye { inherit pkgs; };
  eyeCameras = import ./eye-camera { inherit pkgs; };
  roommap = import ./roommap { inherit pkgs; };
  passthrough = import ./room/passthrough.nix { inherit pkgs; };
  tools = pkgs.callPackage ../package.nix { };
  src = pkgs.fetchzip {
    url = "https://gitlab.freedesktop.org/DByte308/monado-p-3-c-extended/-/archive/646158779e4708332a5a206beeabe16f0954c07e/monado-p-3-c-extended-646158779e4708332a5a206beeabe16f0954c07e.tar.gz";
    hash = "sha256-CFQDc13neCRB3wN2Z0LYcSxgZzgIOa9bZoDgrJKjVjM=";
  };
  displayConfigs = pkgs.fetchzip {
    url = "https://gitlab.com/notfranko/pimax-configs/-/archive/0a0fdccc0cd69821dddf7d4a3e8fcc942e45328c/pimax-configs-0a0fdccc0cd69821dddf7d4a3e8fcc942e45328c.tar.gz";
    hash = "sha256-bUFGpl5VnZSrwuXwb6c/MzUcIv3htLq2sMmeK774e/4=";
  };
  basalt = pkgs.basalt-monado.overrideAttrs (_: {
    pname = "pimax-basalt";
    version = "unstable-709631d";
    src = pkgs.fetchFromGitLab {
      domain = "gitlab.freedesktop.org";
      owner = "DByte308";
      repo = "basalt-p-3-c-extended";
      rev = "709631d77483dc402de5e7bc77f1b8dfed24c6d2";
      fetchSubmodules = true;
      hash = "sha256-HWO0GZvSMHovb3X0MZMdhfxfPp8k7Q+MmeMA5CEZdwM=";
    };
    # The fork pins the Eigen headers it builds against as a submodule.
    cmakeFlags = [
      (lib.cmakeBool "BUILD_TESTS" false)
      (lib.cmakeBool "BASALT_INSTANTIATIONS_DOUBLE" false)
      (lib.cmakeBool "BASALT_BUILD_SHARED_LIBRARY_ONLY" true)
      (lib.cmakeFeature "CXX_MARCH" "x86-64")
    ];
  });
  cargoDeps = pkgs.rustPlatform.fetchCargoVendor {
    inherit src;
    name = "pimax-monado-cargo";
    patches = [ ./serde-json.patch ];
    hash = "sha256-nERjKS13GfE2M+JCb05AbLSDSjJJYjYznZk7z/BwPO8=";
  };
  # The compositor runs inside the app, or as monado-service in a process of its own.
  build = serviceSupport: (pkgs.monado.override { inherit serviceSupport; onnxruntime = hands.onnx; }).overrideAttrs (prev: {
    pname = "pimax-monado" + lib.optionalString serviceSupport "-service";
    version = "unstable-6461587";
    inherit src cargoDeps;
    patches = [
      ./serde-json.patch
      ./config-data.patch
      ./dream-air-panel.patch
      ./panel-sleep/driver.patch
      ./dream-air-randr.patch
      ./optional-peek.patch
      ./eye/driver.patch
      ./hand-tracking/p3c.patch
      ./steamvr-dream-air.patch
      ./room/driver.patch
      ./roommap/ring-writers.patch
      ./panel-sleep/bridge-status.patch
      ./room/status.patch
      ./ipd/status.patch
      ./room/private-runtime.patch
      ./controllers/link.patch
      ./controllers/queues.patch
      ./bounded-shutdown.patch
    ]
    ++ lib.optionals serviceSupport [
      ./present-semaphores.patch
      ./bounded-frame-wait.patch
      ./nvidia-direct-present.patch
    ];
    env = (prev.env or { }) // {
      PIMAX_CONFIG_DATA = "${displayConfigs}";
      PIMAX_GPU_PYTHON = lib.getExe pkgs.python3;
      PIMAX_GPU_PROBE = "${../bin/pimax_drm.py}";
      PIMAX_ROOM_MATCHER = "${roommap}/bin/p3c-roommap";
    };
    postPatch = hands.postPatch + ''
      cp ${./controllers/link.rs} src/xrt/drivers/pimax_p3c/src/device/link.rs
      cp ${./controllers/queues.hpp} src/xrt/tracking/constellation/queues.hpp
      cp ${./panel-sleep/panel_sleep.rs} src/xrt/drivers/pimax_p3c/src/device/session/panel_sleep.rs
      cp ${./room/recall.rs} src/xrt/drivers/pimax_p3c/src/device/camera/recall.rs
      cp ${./room/viewpoint.rs} src/xrt/drivers/pimax_p3c/src/device/camera/viewpoint.rs
      cp ${./runtime-dir.rs} src/xrt/drivers/pimax_p3c/src/runtime_dir.rs
      cp ${./room/private-config.rs} src/xrt/drivers/pimax_p3c/src/private_config.rs
      substituteInPlace src/xrt/auxiliary/tracking/t_tracker_slam.cpp \
        --replace-fail '#define PREFERRED_VIT_SYSTEM_LIBRARY "libbasalt.so"' \
          '#define PREFERRED_VIT_SYSTEM_LIBRARY "${basalt}/lib/libbasalt.so"'
      substituteInPlace src/xrt/rust/monado-build/src/lib.rs \
        --replace-fail 'line.strip_circumfix("/* #undef ", " */")' \
          'line.strip_prefix("/* #undef ").and_then(|rest| rest.strip_suffix(" */"))'
      substituteInPlace src/xrt/drivers/pimax_p3c/src/device/session/volume_keys.rs \
        --replace-fail 'Command::new("pactl")' 'Command::new("${lib.getBin pkgs.pulseaudio}/bin/pactl")'
      substituteInPlace src/xrt/drivers/pimax_p3c/src/device/hmd/mod.rs \
        --replace-fail 'Box::as_mut_ptr(&mut self.tracking_origin)' \
          '(&raw mut *self.tracking_origin)'
    '';
    nativeBuildInputs =
      prev.nativeBuildInputs
      ++ (with pkgs; [
        rustc
        cargo
        corrosion
        rustPlatform.cargoSetupHook
        rustPlatform.bindgenHook
      ]);
    buildInputs = prev.buildInputs ++ [ pkgs.ceres-solver ];
    cmakeFlags = prev.cmakeFlags ++ hands.cmakeFlags ++ [
      (lib.cmakeFeature "Corrosion_DIR" "${pkgs.corrosion}/lib/cmake/Corrosion")
      (lib.cmakeBool "XRT_BUILD_DRIVER_PIMAX_P3C" true)
      (lib.cmakeBool "XRT_FEATURE_SLAM" true)
      (lib.cmakeBool "XRT_OPENXR_INSTALL_ACTIVE_RUNTIME" false)
    ];
  });
  monado = build false;
  service = build true;
  ipd = import ./ipd { inherit pkgs service; };
  handTests = import ./hand-tracking/check.nix { inherit pkgs monado; inherit (hands) models; };
  launcherScript = pkgs.replaceVars ./pimax-openxr {
    python = lib.getExe pkgs.python3;
    manifest = "${monado}/share/openxr/1/openxr_monado.json";
    service = "${service}/bin/monado-service";
    serviceManifest = "${service}/share/openxr/1/openxr_monado.json";
    tracker = "${basalt}/lib/libbasalt.so";
  };
  roomSetup = pkgs.replaceVars ./room/setup.py {
    matcher = "${roommap}/bin/p3c-roommap";
    viewer = "${passthrough}/bin/xrpassthrough";
  };
  roomCommand = pkgs.replaceVars ./room/setup.sh {
    inherit tools;
    bash = lib.getExe pkgs.bash;
    python = lib.getExe pkgs.python3;
  };
  eyeCommand = pkgs.replaceVars ./eye/run.sh {
    inherit eyes tools;
    bash = lib.getExe pkgs.bash;
    python = lib.getExe pkgs.python3;
  };
  runScript = pkgs.replaceVars ./pimax-run.sh {
    inherit tools;
    bash = lib.getExe pkgs.bash;
  };
  launcher = pkgs.runCommand "pimax-openxr" { } ''
    install -Dm755 ${launcherScript} "$out/libexec/pimax-openxr"
    install -m644 ${roomSetup} "$out/libexec/room-setup.py"
    install -m755 ${roomCommand} "$out/libexec/pimax-room-setup"
    install -m755 ${eyeCommand} "$out/libexec/pimax-eye"
    install -m644 ${../bin/pimax_drm.py} "$out/libexec/pimax_drm.py"
    mkdir -p "$out/bin" "$out/share"
    install -m755 ${runScript} "$out/bin/pimax-run"
    ln -s ../libexec/pimax-openxr "$out/bin/pimax-openxr"
    ln -s ../libexec/pimax-room-setup "$out/bin/pimax-room-setup"
    ln -s ../libexec/pimax-eye "$out/bin/pimax-eye"
    ln -s ${ipd}/bin/pimax-ipd "$out/bin/pimax-ipd"
    ln -s ${eyeCameras}/bin/pimax-eye-cameras "$out/bin/pimax-eye-cameras"
    ln -s ${passthrough}/bin/xrpassthrough "$out/bin/xrpassthrough"
    ln -s ${monado}/share/steamvr-monado "$out/share/steamvr-monado"
  '';
in
{
  controllerCheck = pkgs.runCommandCC "pimax-controller-check" { nativeBuildInputs = [ pkgs.rustc ]; } ''
    rustc --edition=2021 --test ${./controllers/link.rs} -o test-link
    ./test-link
    "$CXX" -std=c++20 -pthread -Wall -Wextra -Werror \
      -isystem ${src}/src/xrt/include -isystem ${src}/src/xrt/auxiliary \
      -I${./controllers} ${./controllers/test-queues.cpp} -o test-queues
    ./test-queues
    touch "$out"
  '';
  randrCheck = import ./randr/check.nix { inherit pkgs monado; };
  handTrackingCheck = handTests.check;
  handTrackingReplay = handTests.replay;
  inherit
    monado
    service
    ipd
    basalt
    eyes
    eyeCameras
    displayConfigs
    launcher
    roommap
    passthrough
    ;
}
