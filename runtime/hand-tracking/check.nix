{ pkgs, monado, models }:
let
  # Public HOT3D loader fixture, derived only in the offline test.
  source = "https://raw.githubusercontent.com/facebookresearch/hot3d/2aaf8d1c265feba21f2d05610188983481b13b23/hot3d/data_loaders/tests/data_sample/Quest3/P0002_273c2819";
  calibration = pkgs.fetchurl {
    url = "${source}/camera_models.json";
    sha256 = "e1bb6b3535556ffc30e58539081af672ff418ae46561b0cac9c46e27d3109c5d";
  };
  recording = pkgs.fetchurl {
    url = "${source}/recording.vrs";
    sha256 = "2ba29287b559d60f27ad98d59f68a7f52f8c1c4d9c4a5c5eaff547657d9eb2b8";
  };
  python = pkgs.python3.withPackages (p: [ p.numpy p.pillow ]);
  replay = monado.overrideAttrs (prev: {
    pname = "pimax-hand-replay";
    postPatch = prev.postPatch + ''
      dir=src/xrt/tracking/hand/mercury
      cp ${./check.cpp} "$dir/pimax_hand_check.cpp"
      cat >> "$dir/CMakeLists.txt" <<'CMAKE'
      add_executable(pimax_hand_check pimax_hand_check.cpp)
      target_link_libraries(pimax_hand_check PRIVATE t_ht_mercury aux_tracking)
      target_include_directories(pimax_hand_check PRIVATE ''${OpenCV_INCLUDE_DIRS})
      CMAKE
    '';
    buildPhase = ''
      cmake --build . --target pimax_hand_check -j "$NIX_BUILD_CORES"
    '';
    installPhase = ''
      install -Dm755 ./src/xrt/tracking/hand/mercury/pimax_hand_check "$out/bin/pimax-hand-replay"
    '';
    doCheck = false;
    doInstallCheck = false;
    postFixup = "";
  });
in
{
  inherit replay;
  check = pkgs.runCommand "pimax-hand-tracking-check" { } ''
    ${python}/bin/python ${./fixture.py} ${recording} ${calibration}
    mkdir -p "$out"
    ${replay}/bin/pimax-hand-replay stereo.json stereo.png ${models} | tee "$out/result"
  '';
}
