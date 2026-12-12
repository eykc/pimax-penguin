{ pkgs }:
let
  python = pkgs.python3.withPackages (p: [ p.pillow ]);
in
pkgs.stdenv.mkDerivation {
  pname = "pimax-xrpassthrough";
  version = "1";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.pkg-config python ];
  buildInputs = [ pkgs.openxr-loader pkgs.vulkan-loader pkgs.vulkan-headers ];
  dontConfigure = true;
  buildPhase = ''
    runHook preBuild
    python ${./passthrough-labels.py} > cue-atlas.h
    cp ${./xrpassthrough.c} xrpassthrough.c
    cp ${./passthrough-status.h} passthrough-status.h
    cp ${./passthrough-camera.h} passthrough-camera.h
    cp ${./passthrough-floor.h} passthrough-floor.h
    cp ${./passthrough-timing.h} passthrough-timing.h
    $CC -std=c11 -O2 -I${../xr-view} xrpassthrough.c ${../xr-view}/xr-view.c \
      -o xrpassthrough $(pkg-config --cflags --libs openxr vulkan) -lm
    runHook postBuild
  '';
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    cp ${./passthrough-check.c} check.c
    $CC -std=c11 -O2 -I${../xr-view} check.c ${../xr-view}/xr-view.c \
      -o check $(pkg-config --cflags --libs openxr vulkan) -lm
    ./check
    ./xrpassthrough --help
    runHook postCheck
  '';
  installPhase = ''
    install -Dm755 xrpassthrough "$out/bin/xrpassthrough"
  '';
}
