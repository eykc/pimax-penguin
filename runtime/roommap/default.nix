{ pkgs }:

pkgs.rustPlatform.buildRustPackage {
  pname = "p3c-roommap";
  version = "0.1.0-unstable-b20c329";
  src = import ./source.nix pkgs;
  sourceRoot = "source/roommap";
  cargoPatches = [ ../serde-json.patch ];
  cargoHash = "sha256-DaOoqOJ4UCiyyNZ+qJAR3Bc7ydWDF9Tl99BUhzP0fa8=";
  patches = [ ./live-session.patch ./contact.patch ./setup-progress.patch ./private-runtime.patch ];
  postPatch = ''
    cp ${./guide.rs} src/guide.rs
    cp ${./session.rs} src/session.rs
    cp ${../runtime-dir.rs} src/runtime_dir.rs
    cp ${./contact.rs} src/contact.rs
    cat ${./cold-start.rs} >> tests/pipeline.rs
  '';
}
