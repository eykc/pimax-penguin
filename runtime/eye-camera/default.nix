{ pkgs }:
let
  python = pkgs.python3.withPackages (p: [ p.pillow p.tkinter ]);
in
pkgs.runCommand "pimax-eye-cameras" {
  nativeBuildInputs = [ python pkgs.xvfb-run pkgs.imagemagick ];
} ''
  mkdir -p "$out/bin"
  cat > "$out/bin/pimax-eye-cameras" <<'SH'
#!${pkgs.runtimeShell}
exec ${python}/bin/python3 -I ${./view.py} "$@"
SH
  chmod +x "$out/bin/pimax-eye-cameras"
  xvfb-run -a -s '-screen 0 800x600x24 -nolisten tcp' python3 ${./check.py} "$out/bin/pimax-eye-cameras"
''
