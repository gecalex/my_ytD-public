{
  description = "my_ytD — YouTube/Rutube/VK Video download manager with GTK4 GUI";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        pythonPkgs = ps: with ps; [
          pygobject3
          tomli-w
          yt-dlp
        ];
        pythonEnv = pkgs.python3.withPackages pythonPkgs;
        devPython = pkgs.python3.withPackages (ps: pythonPkgs ps ++ [ ps.pytest ]);
        liveSmoke = pkgs.writeShellApplication {
          name = "my_ytd-live-smoke";
          runtimeInputs = with pkgs; [
            curl
            yt-dlp
            python3
            libnotify
            coreutils
            gnugrep
          ];
          # Скрипт сам управляет режимом ошибок (set -uo pipefail).
          bashOptions = [ ];
          text = builtins.readFile ./scripts/live-smoke.sh;
        };
      in
      {
        packages.default = pkgs.stdenv.mkDerivation {
          pname = "my_ytd";
          version = "0.7.5";

          src = pkgs.lib.cleanSourceWith {
            src = ./.;
            filter = name: type:
              let base = baseNameOf (toString name);
              in base != ".git"
              && base != "result"
              && base != "docs"
              && base != ".nix-cache";
          };

          nativeBuildInputs = with pkgs; [
            wrapGAppsHook4
            gobject-introspection
          ];

          buildInputs = with pkgs; [
            pythonEnv
            gtk4
            libadwaita
            wl-clipboard
            ffmpeg
          ];

            installPhase = ''
              mkdir -p $out/bin $out/lib
              cp -r src/my_ytd $out/lib/
              cat > $out/bin/my_ytd << EOF
#!${pythonEnv}/bin/python3
import os, sys
sys.path.insert(0, "$out/lib")
os.environ["PATH"] = "${pythonEnv}/bin:" + os.environ.get("PATH", "")
if os.path.isdir("/run/opengl-driver/lib"):
    os.environ.setdefault("LD_LIBRARY_PATH", "/run/opengl-driver/lib")
from my_ytd.main import main
main()
EOF
              chmod +x $out/bin/my_ytd
            '';
        };

        packages.live-smoke = liveSmoke;

        apps.default = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/my_ytd";
        };

        devShells.default = pkgs.mkShell {
          buildInputs = with pkgs; [
            devPython
            gtk4
            libadwaita
            gobject-introspection
            wrapGAppsHook4
            ffmpeg
            xvfb-run
            curl
            libnotify
            ruff
            shellcheck
          ];

          shellHook = ''
            export GI_TYPELIB_PATH=/run/opengl-driver/lib/girepository-1.0:''${GI_TYPELIB_PATH:-}
            export LD_LIBRARY_PATH=/run/opengl-driver/lib:''${LD_LIBRARY_PATH:-}
            export PYTHONPATH=$PWD/src:$PYTHONPATH
          '';
        };
      }
    ) // {
      homeModules.default = import ./nix/home-manager.nix { inherit self; };
    };
}
