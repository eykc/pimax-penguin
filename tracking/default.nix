{
  stdenv,
  openxr-loader,
  python3,
}:

stdenv.mkDerivation {
  pname = "pimax-track";
  version = "0.1.0";
  src = ./.;
  buildInputs = [
    openxr-loader
    python3
  ];
  buildPhase = ''
    runHook preBuild
    $CC -std=c11 -O2 -Wall -Wextra -Werror pose.c -o pimax-pose -lopenxr_loader -lm
    runHook postBuild
  '';
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    python3 test_track.py
    runHook postCheck
  '';
  installPhase = ''
    runHook preInstall
    install -Dm755 -t "$out/libexec/pimax-penguin" pimax-pose pimax-track
    mkdir -p "$out/bin"
    ln -s ../libexec/pimax-penguin/pimax-track "$out/bin/pimax-track"
    runHook postInstall
  '';
}
