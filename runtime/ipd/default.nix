{ pkgs, service }:
pkgs.stdenv.mkDerivation {
  pname = "pimax-ipd";
  version = "1";
  dontUnpack = true;
  nativeBuildInputs = [ pkgs.pkg-config pkgs.makeWrapper ];
  buildInputs = [ pkgs.python3 pkgs.openxr-loader pkgs.vulkan-loader pkgs.vulkan-headers pkgs.cairo ];
  dontConfigure = true;
  buildPhase = ''
    cp ${./notice.c} notice.c
    $CC -std=c11 -O2 -I${../xr-view} notice.c ${../xr-view}/xr-view.c \
      -o notice $(pkg-config --cflags --libs openxr vulkan cairo) -lm
  '';
  doCheck = true;
  checkPhase = ''
    export FONTCONFIG_FILE=${pkgs.makeFontsConf { fontDirectories = [ pkgs.dejavu_fonts ]; }}
    $CC -std=c11 -O2 -I. -I${../xr-view} ${./check.c} \
      -o check $(pkg-config --cflags --libs openxr vulkan cairo) -lm
    ./check
  '';
  installPhase = ''
    install -Dm755 ${../../bin/pimax-ipd} "$out/libexec/pimax-ipd"
    install -m644 ${../../bin/pimax_usb.py} "$out/libexec/pimax_usb.py"
    install -m755 notice "$out/libexec/pimax-ipd-notice"
    wrapProgram "$out/libexec/pimax-ipd-notice" \
      --set XR_RUNTIME_JSON "${service}/share/openxr/1/openxr_monado.json"
    mkdir -p "$out/bin"
    ln -s ../libexec/pimax-ipd "$out/bin/pimax-ipd"
  '';
}
