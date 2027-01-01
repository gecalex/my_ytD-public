from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from typing import Optional

import gi
from gi.repository import GLib, GObject

from ..application.config_service import ConfigService
from ..application.sources import SOURCES
from . import platform as platform_module

gi.require_version("GObject", "2.0")
gi.require_version("GLib", "2.0")


logger = logging.getLogger(__name__)


# Проба идёт напрямую, без прокси из окружения. Одного google мало: провайдер
# может его блокировать, а Rutube при этом доступен — тогда прямой источник
# молча висел бы в PENDING. Поэтому проверяем два независимых адреса.
DEFAULT_PROBE_URLS = (
    "https://www.google.com/generate_204",
    "https://rutube.ru/",
)
DEFAULT_PROBE_URL = DEFAULT_PROBE_URLS[0]
# Цели источников: их доступность определяет, можно ли качать именно этот
# источник. Адреса берутся из реестра, монитор не знает имён источников.
SOURCE_PROBE_URLS = tuple(source.probe_url for source in SOURCES)
PROBE_TIMEOUT_SECONDS = 4


class NetworkMonitor(GObject.GObject):
    """Periodic lightweight connectivity probe.

    Emits ``connectivity-changed`` with the new online boolean whenever the
    probe result changes.
    """

    __gtype_name__ = "MyYtdNetworkMonitor"

    __gsignals__ = {
        "connectivity-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
    }

    def __init__(
        self,
        config_service: ConfigService | None = None,
        probe_interval_seconds: int = 30,
        probe_url: str = DEFAULT_PROBE_URL,
        probe_urls: tuple[str, ...] | None = None,
        online_initial: bool = True,
    ):
        super().__init__()
        self._config_service = config_service
        if config_service is not None:
            probe_interval_seconds = config_service.connectivity_probe_interval_seconds
        self._probe_interval_seconds = max(1, probe_interval_seconds)
        urls = list(probe_urls) if probe_urls is not None else list(DEFAULT_PROBE_URLS)
        if probe_url not in urls:
            urls.insert(0, probe_url)
        for url in SOURCE_PROBE_URLS:
            if url not in urls:
                urls.append(url)
        self._probe_urls = tuple(urls)
        self._online = online_initial
        # Результат последней пробы по каждому адресу; пусто до первой пробы.
        self._reach: dict[str, bool] = {}
        self._lock = threading.Lock()
        self._timeout_id: int = 0
        self._shutdown = False

    @property
    def online(self) -> bool:
        with self._lock:
            return self._online

    def reachable(self, url: str) -> bool:
        """Доступна ли цель (например, probe_url источника) по последней пробе.

        До первой пробы адрес не известен — возвращаем общий статус сети.
        """
        with self._lock:
            if url in self._reach:
                return self._reach[url]
            return self._online

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            timeout_id = self._timeout_id
            self._timeout_id = 0
        if timeout_id:
            GLib.source_remove(timeout_id)

    def start(self) -> None:
        with self._lock:
            if self._timeout_id:
                return
            self._shutdown = False
        self._schedule_probe()

    def _schedule_probe(self) -> None:
        with self._lock:
            if self._shutdown or self._timeout_id:
                return
            self._timeout_id = GLib.timeout_add_seconds(
                self._probe_interval_seconds, self._on_probe_timer
            )

    def _on_probe_timer(self) -> bool:
        """Таймер сработал: проба уходит в фоновый поток, UI не блокируется.

        Раньше проба шла прямо в обработчике GLib на главном потоке: при
        выключенной сети 5 адресов × (curl 4с + urllib 4с) вешали окно на
        десятки секунд каждые 30 секунд.
        """
        with self._lock:
            self._timeout_id = 0
            if self._shutdown:
                return False
        thread = threading.Thread(
            target=self._probe_in_thread,
            name="my-ytd-network-probe",
            daemon=True,
        )
        thread.start()
        return False

    def _probe_in_thread(self) -> None:
        with self._lock:
            reach_before = dict(self._reach)
        try:
            online = self._probe()
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Connectivity probe failed: %s", exc)
            online = False
        if self._shutdown:
            return
        GLib.idle_add(self._apply_probe_result, online, reach_before)

    def _run_probe(self) -> None:
        """Синхронная проба (тесты/диагностика): применить результат и продолжить."""
        if self._shutdown:
            return
        with self._lock:
            reach_before = dict(self._reach)
        try:
            online = self._probe()
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Connectivity probe failed: %s", exc)
            online = False
        self._apply_probe_result(online, reach_before)

    def _apply_probe_result(self, online: bool, reach_before: dict[str, bool]) -> bool:
        with self._lock:
            if self._shutdown:
                return False
            changed = online != self._online
            self._online = online
            reach_changed = reach_before != self._reach
        # Сигнал уходит и при смене доступности отдельной цели: очередь должна
        # перепроверить, можно ли стартовать ожидающие элементы.
        if changed or reach_changed:
            GLib.idle_add(self.emit, "connectivity-changed", online)
        self._schedule_probe()
        return False

    def _proxy(self) -> Optional[str]:
        """Прокси из настроек ([network].proxy) или None (системный маршрут)."""
        if self._config_service is None:
            return None
        return self._config_service.proxy or None

    def _probe(self) -> bool:
        """Проверить все адреса и вернуть общий статус сети.

        Сеть «есть», если отвечает хотя бы один адрес. Поимённые результаты
        сохраняются для reachable(): YouTube может быть недоступен, пока сеть
        в целом работает (и наоборот).
        """
        results: dict[str, bool] = {}
        for url in self._probe_urls:
            ok = False
            curl = self._find_curl()
            if curl is not None:
                try:
                    ok = self._probe_with_curl(curl, url)
                except Exception as exc:
                    logger.debug(
                        "Connectivity probe via curl failed (%s): %s", url, exc
                    )
            if not ok:
                ok = self._probe_with_urllib(url)
            results[url] = ok
        with self._lock:
            self._reach = results
        return any(results.values())

    def _probe_with_urllib(self, url: str) -> bool:
        # GET с Range вместо HEAD: VK на HEAD отвечает 418, а редирект-петля
        # vkvideo.ru/ в urllib приходит как HTTPError(302) — это всё равно
        # признак доступного хоста. Range не даёт тянуть тело страницы.
        request = urllib.request.Request(
            url,
            method="GET",
            headers={"User-Agent": "my_ytD/0.2", "Range": "bytes=0-0"},
        )
        # Без прокси — системный маршрут (VPN уровня IP работает так). С прокси
        # из настроек — проба идёт через него, как и загрузка.
        proxy = self._proxy()
        handler = (
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            if proxy
            else urllib.request.ProxyHandler({})
        )
        opener = urllib.request.build_opener(handler)
        try:
            with opener.open(request, timeout=PROBE_TIMEOUT_SECONDS) as response:
                return 200 <= response.status < 400
        except urllib.error.HTTPError as exc:
            # 3xx (редирект-петля) и прочие HTTP-ответы говорят, что хост
            # доступен; 403/418/5xx — что запрос блокируется.
            return 200 <= exc.code < 400
        except urllib.error.URLError as exc:
            logger.debug("Connectivity probe URLError: %s", exc.reason)
            return False
        except Exception as exc:
            logger.debug("Connectivity probe error: %s", exc)
            return False

    @staticmethod
    def _find_curl() -> Optional[str]:
        return shutil.which("curl")

    def _probe_with_curl(self, curl: str, url: str) -> bool:
        proxy = self._proxy()
        route = ["--proxy", proxy] if proxy else ["--noproxy", "*"]
        result = subprocess.run(
            [
                curl,
                "-4",
                *route,
                "--max-time",
                str(PROBE_TIMEOUT_SECONDS),
                "--silent",
                "--output",
                os.devnull,
                "--write-out",
                "%{http_code}",
                url,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT_SECONDS + 2,
            **platform_module.no_window_kwargs(),
        )
        if result.returncode != 0:
            return False
        try:
            code = int(result.stdout.strip())
        except ValueError:
            return False
        return 200 <= code < 400

    @staticmethod
    def _proxy_from_env() -> Optional[str]:
        """Прокси из окружения (для диагностики; проба ходит напрямую)."""
        for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
            value = os.environ.get(key)
            if not value:
                continue
            if value.startswith(("http://", "https://", "socks4://", "socks5://")):
                return value
        return None
