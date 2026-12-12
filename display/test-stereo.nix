{
  pkgs ? import <nixpkgs> { },
}:

let
  client = pkgs.callPackage ./stereo.nix { };
  runtime = import ../runtime { inherit pkgs; };
  python = pkgs.python3.withPackages (p: [ p.xlib ]);
in
pkgs.runCommand "pimax-openxr-stereo-check" { } ''
  mkdir -m700 runtime
  export XDG_RUNTIME_DIR="$PWD/runtime" XDG_CONFIG_HOME="$PWD/config" XDG_CACHE_HOME="$PWD/cache"
  export VK_DRIVER_FILES="${pkgs.mesa}/share/vulkan/icd.d/lvp_icd.x86_64.json"
  export SIMULATED_ENABLE=1 XRT_COMPOSITOR_FORCE_XCB=1 XRT_COMPOSITOR_SCALE_PERCENTAGE=50
  export XR_RUNTIME_JSON="${runtime.monado}/share/openxr/1/openxr_monado.json"
  ${pkgs.xvfb-run}/bin/xvfb-run -a -s "-screen 0 1600x900x24 -nolisten tcp" \
    ${python}/bin/python3 ${./verify_stereo.py} ${client}/bin/pimax-stereo

  # A FIFO in place of the runtime library stalls the loader before the first frame.
  mkfifo stalled.so
  echo '{"file_format_version":"1.0.0","runtime":{"library_path":"./stalled.so"}}' > stalled.json
  status=0
  XR_RUNTIME_JSON="$PWD/stalled.json" timeout --signal=KILL 50s \
    ${client}/bin/pimax-stereo </dev/null || status=$?
  test "$status" -eq 124
  touch "$out"
''
