{ pkgs }:
pkgs.stdenv.mkDerivation {
  pname = "pimax-eye-viewer";
  version = "0.1.0";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.pkg-config pkgs.python3 ];
  buildInputs = [ pkgs.openxr-loader pkgs.vulkan-loader pkgs.vulkan-headers ];
  dontConfigure = true;
  buildPhase = ''
    runHook preBuild
    $CC -std=c11 -O2 -D_POSIX_C_SOURCE=200809L -I${../xr-view} \
      ${./gaze-view.c} ${../xr-view/xr-view.c} -o gaze-view \
      $(pkg-config --cflags --libs openxr vulkan) -lm
    runHook postBuild
  '';
  doCheck = true;
  checkPhase = ''
    cp ${./gaze.py} gaze.py
    cp ${./test_gaze.py} test_gaze.py
    python3 -B -m unittest test_gaze
  '';
  installPhase = ''
    install -Dm755 gaze-view "$out/libexec/gaze-view"
    install -m644 ${./gaze.py} "$out/libexec/gaze.py"
  '';
}
