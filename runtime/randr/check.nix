{ pkgs, monado }:
monado.overrideAttrs (old: {
  pname = "pimax-randr-check";
  postPatch = old.postPatch + ''
    cp ${./check.c} src/xrt/compositor/main/pimax_randr_check.c
    cat >> src/xrt/compositor/main/CMakeLists.txt <<'CMAKE'
    add_executable(pimax_randr_check EXCLUDE_FROM_ALL pimax_randr_check.c)
    target_link_libraries(pimax_randr_check PRIVATE comp_main aux_util aux_os aux_vk comp_util aux_render)
    CMAKE
  '';
  buildPhase = ''
    cmake --build . --target pimax_randr_check -j "$NIX_BUILD_CORES"
  '';
  installPhase = ''
    ${pkgs.xvfb-run}/bin/xvfb-run -a ./src/xrt/compositor/main/pimax_randr_check
    touch "$out"
  '';
  dontFixup = true;
})
