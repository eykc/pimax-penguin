{ pkgs }:

let
  inherit (pkgs) lib;
  revision = "37a8a81bc8f433ac6cbdf2471909d2bac74beca1";
  model = name: sha256: {
    inherit name;
    path = pkgs.fetchurl {
      url = "https://gitlab.freedesktop.org/monado/utilities/hand-tracking-models/-/raw/${revision}/${name}";
      inherit sha256;
    };
  };
  models = pkgs.linkFarm "mercury-hand-models" [
    (model "grayscale_detection_160x160.onnx" "1f1a039a266e13dc186bb884430ebd9c8216bdda680ab08a533d4c671f27ed36")
    (model "grayscale_keypoint_jan18.onnx" "40c0daa598cedb993b54fff17685231b7465d6db342656c401b01c2029efd1d5")
  ];
  # Some ONNX builds request an executable stack. Keep client processes NX.
  onnx = pkgs.runCommand "onnxruntime-nx-${pkgs.onnxruntime.version}" { } ''
    mkdir -p "$out/lib"
    ln -s ${lib.getDev pkgs.onnxruntime}/include "$out/include"
    cp -a ${lib.getLib pkgs.onnxruntime}/lib/libonnxruntime*.so* "$out/lib/"
    chmod u+w "$out/lib/libonnxruntime.so.${pkgs.onnxruntime.version}"
    ${lib.getExe' pkgs.patchelfUnstable "patchelf"} --clear-execstack \
      "$out/lib/libonnxruntime.so.${pkgs.onnxruntime.version}"
  '';
in
{
  inherit models onnx;
  cmakeFlags = [
    (lib.cmakeBool "XRT_HAVE_ONNXRUNTIME" true)
    (lib.cmakeBool "XRT_MODULE_MERCURY_HANDTRACKING" true)
    (lib.cmakeBool "XRT_BUILD_DRIVER_HANDTRACKING" true)
  ];
  postPatch = ''
    cp ${./hands.rs} src/xrt/drivers/pimax_p3c/src/device/hands.rs
    substituteInPlace src/xrt/auxiliary/util/u_file.c \
      --replace-fail '"/usr/local/share%s", suffix' '"%s", "${models}"'
  '';
}
