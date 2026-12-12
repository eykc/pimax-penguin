{
  config,
  lib,
  pkgs,
  ...
}:

{
  options.hardware.pimax.backportDisplayQuirk = lib.mkOption {
    type = lib.types.bool;
    default = true;
    description = "Patch the kernel to mark the Dream Air as a non-desktop display for leasing.";
  };

  options.hardware.pimax.nvidiaPatches = lib.mkOption {
    type = lib.types.listOf lib.types.path;
    default = [ ./nvidia-dual-head.patch ];
    readOnly = true;
    description = "Patches for NVIDIA's open kernel modules. Add them to your driver's patchesOpen.";
  };

  config = {
    # The mainboard drops off USB about every five seconds if its IMU queue fills.
    # Remove this parameter once the host kernel ships ALWAYS_POLL for 34a4:0044.
    boot.kernelParams = [ "usbhid.quirks=0x34a4:0x0044:0x400" ];
    boot.kernelPatches = lib.optionals config.hardware.pimax.backportDisplayQuirk [
      {
        name = "pimax-dream-air-non-desktop";
        # Detect backports by inspecting the configured source, regardless of version.
        patch =
          pkgs.runCommand "pimax-dream-air-non-desktop.patch"
            {
              kernelSource = config.boot.kernelPackages.kernel.src;
            }
            ''
              file=drivers/gpu/drm/drm_edid.c
              if test -d "$kernelSource"; then
                cp "$kernelSource/$file" drm_edid.c
              else
                tar -xOf "$kernelSource" --wildcards "*/$file" > drm_edid.c
              fi
              if tr -d '[:space:]' < drm_edid.c | grep -F "EDID_QUIRK('P','V','R',0x1019,BIT(EDID_QUIRK_NON_DESKTOP))" >/dev/null; then
                touch "$out"
              else
                cp ${./dream-air-non-desktop.patch} "$out"
              fi
            '';
      }
    ];
    assertions = [
      {
        assertion = lib.count (lib.hasPrefix "usbhid.quirks=") config.boot.kernelParams <= 1;
        message = "Combine USB HID quirks in one comma-separated usbhid.quirks= parameter.";
      }
    ];

    environment.systemPackages = [
      config.programs.steam.package.run
      (pkgs.callPackage ../package.nix { })
      (pkgs.callPackage ../display/package.nix { })
      (pkgs.callPackage ../display/stereo.nix { })
      (pkgs.callPackage ../tracking { })
      (import ../runtime { inherit pkgs; }).launcher
    ];
    environment.pathsToLink = [ "/share/steamvr-monado" ];

    # logind consumes the uaccess tag in 73-seat-late.rules.
    services.udev.packages = [
      (pkgs.writeTextFile {
        name = "pimax-dream-air-udev";
        destination = "/lib/udev/rules.d/70-pimax-dream-air.rules";
        text = builtins.readFile ./70-pimax-dream-air.rules;
      })
    ];
  };
}
