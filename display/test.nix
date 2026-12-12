{
  pkgs ? import <nixpkgs> { },
}:

let
  python = pkgs.python3.withPackages (p: [ p.xlib ]);
in
pkgs.runCommand "pimax-pattern-check" { } ''
  cp ${./pimax-pattern} pimax-pattern
  cp ${./test_pattern.py} test_pattern.py
  export PIMAX_TEST_XVFB=1
  ${pkgs.xvfb-run}/bin/xvfb-run -a -s "-screen 0 8000x4000x24 -nolisten tcp" \
    ${python}/bin/python3 test_pattern.py
  touch "$out"
''
