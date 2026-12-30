{
  self,
}:

{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.programs.my_ytd;
  system = pkgs.stdenv.hostPlatform.system;
in
{
  options.programs.my_ytd = {
    enable = lib.mkEnableOption "my_ytD — GTK4 YouTube/Rutube/VK Video download manager";

    package = lib.mkOption {
      type = lib.types.package;
      default = self.packages.${system}.default;
      defaultText = lib.literalExpression "my_ytD.packages.\${system}.default";
      description = "Пакет my_ytD с бинарником my_ytd.";
    };

    service = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = ''
          Установить user-сервис `my_ytd.service` (`my_ytd --hidden`).
          Он привязан к `graphical-session.target`: стартует при входе в
          графическую сессию и останавливается вместе с ней.
        '';
      };
    };

    smoke = {
      enable = lib.mkEnableOption "еженедельный live smoke my_ytD (user-таймер `my_ytd-smoke.timer`)";

      onCalendar = lib.mkOption {
        type = lib.types.str;
        default = "Mon 14:10";
        description = "Расписание user-таймера live smoke (формат systemd `OnCalendar`).";
      };

      package = lib.mkOption {
        type = lib.types.package;
        default = self.packages.${system}.live-smoke;
        defaultText = lib.literalExpression "my_ytD.packages.\${system}.live-smoke";
        description = "Пакет со скриптом `my_ytd-live-smoke` для таймера.";
      };
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [ cfg.package ];

    systemd.user.services.my_ytd = lib.mkIf cfg.service.enable {
      Unit = {
        Description = "my_ytD — YouTube/Rutube/VK Video Download Manager";
        After = [ "graphical-session.target" ];
        PartOf = [ "graphical-session.target" ];
      };

      Service = {
        Type = "simple";
        ExecStart = "${cfg.package}/bin/my_ytd --hidden";
        Restart = "no";
      };

      Install.WantedBy = [ "graphical-session.target" ];
    };

    systemd.user.services.my_ytd-smoke = lib.mkIf cfg.smoke.enable {
      Unit = {
        Description = "my_ytD live smoke (YouTube/Rutube/VK probes + yt-dlp --simulate)";
        Wants = [ "network-online.target" ];
        After = [ "network-online.target" ];
      };

      Service = {
        Type = "oneshot";
        ExecStart = "${cfg.smoke.package}/bin/my_ytd-live-smoke";
      };
    };

    systemd.user.timers.my_ytd-smoke = lib.mkIf cfg.smoke.enable {
      Unit = {
        Description = "Weekly my_ytD live smoke";
      };

      Timer = {
        OnCalendar = cfg.smoke.onCalendar;
        RandomizedDelaySec = "2m";
        Unit = "my_ytd-smoke.service";
      };

      Install.WantedBy = [ "timers.target" ];
    };
  };
}
