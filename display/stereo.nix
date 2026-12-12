{
  openxr-loader,
  fetchFromGitHub,
  lib,
  coreutils,
  makeWrapper,
}:

openxr-loader.overrideAttrs (prev: {
  pname = "pimax-stereo";
  version = "1.1.54";
  src = fetchFromGitHub {
    owner = "KhronosGroup";
    repo = "OpenXR-SDK-Source";
    tag = "release-1.1.54";
    hash = "sha256-7aip1ymZqQ7XQottD9jVb7SBPAlGaj6e27tH6aXYc2I=";
  };
  patches = (prev.patches or [ ]) ++ [ ./stereo.patch ];
  nativeBuildInputs = (prev.nativeBuildInputs or [ ]) ++ [ makeWrapper ];
  outputs = [ "out" ];
  buildFlags = [ "hello_xr" ];
  installPhase = ''
    runHook preInstall
    cmake --install . --component hello_xr
    mkdir -p "$out/libexec"
    mv "$out/bin/hello_xr" "$out/libexec/pimax-stereo"
    patchelf --add-rpath "${lib.getLib openxr-loader}/lib" "$out/libexec/pimax-stereo"
    makeWrapper ${coreutils}/bin/timeout "$out/bin/pimax-stereo" \
      --set PIMAX_DOUBLE_TAP_PASSTHROUGH 0 \
      --add-flags "--foreground --kill-after=2s 43s $out/libexec/pimax-stereo"
    runHook postInstall
  '';
  postInstall = "";
  meta = prev.meta // {
    description = "Steady eye-specific color patterns for testing OpenXR stereo output";
    mainProgram = "pimax-stereo";
  };
})
