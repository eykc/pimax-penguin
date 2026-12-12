{ python3, writeTextFile }:

let
  python = python3.withPackages (p: [ p.xlib ]);
in
writeTextFile {
  name = "pimax-pattern";
  destination = "/bin/pimax-pattern";
  executable = true;
  text = builtins.replaceStrings [ "#!/usr/bin/env python3" ] [ "#!${python}/bin/python3" ] (
    builtins.readFile ./pimax-pattern
  );
}
