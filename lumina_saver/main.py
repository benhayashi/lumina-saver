import signal
import sys

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QDialog

from lumina_saver import __version__
from lumina_saver.config import ConfigManager
from lumina_saver.idle_tv import IdleTvWeatherService, WeatherFetchWorker
from lumina_saver.indexer import MediaIndexer
from lumina_saver.player_window import PlayerWindow
from lumina_saver.settings_dialog import SettingsDialog  # re-exported for compatibility
from lumina_saver.sleep_inhibitor import SleepInhibitor


class ScannerWorker(QThread):
    progress = Signal(int)

    def __init__(self, indexer: MediaIndexer, config: ConfigManager = None):
        super().__init__()
        self.indexer = indexer
        self.config = config

    def stop(self):
        self.requestInterruption()

    def run(self):
        scan_kwargs = {}
        if self.config is not None:
            scan_kwargs = {
                "media_dirs": self.config.media_directories,
                "excluded_subfolders": self.config.get("excluded_subfolders", []),
                "ignore_hidden_files": bool(self.config.get("ignore_hidden_files", True)),
                "ignore_hidden_folders": bool(self.config.get("ignore_hidden_folders", True)),
                "include_subfolders": bool(self.config.get("include_subfolders", True)),
            }

        # 1. Fast directory scan
        self.indexer.scan_directories(
            progress_callback=lambda count: self.progress.emit(count),
            is_cancelled=self.isInterruptionRequested,
            **scan_kwargs,
        )

        # 2. Lazily inspect unindexed dimensions in the background during idle time
        while not self.isInterruptionRequested():
            updated = self.indexer.populate_unindexed_dimensions(batch_size=50)
            if updated == 0:
                break
            self.msleep(15)  # Yield CPU and network so playback remains 100% smooth


def print_help():
    print(f"""LuminaSaver {__version__} - High-Performance Photo & Video Screensaver and Slideshow

Usage:
  lumina-saver [options]

General Options:
  -h, --help            Show this help message and exit
  -v, --version         Show program version
  -c, --config          Open configuration settings dialog
  -w, --windowed        Run in standalone windowed mode (1280x720)
  -f, --fullscreen      Run in standalone fullscreen mode
  --prevent-sleep       Keep display awake and disable screen timeouts
  --allow-sleep         Allow normal OS display sleep and screen timeouts

Screensaver Options:
  -s, --screensaver     Run in screensaver mode (exits on mouse movement or Esc)
  /s                    Windows screensaver flag (fullscreen screensaver)
  /c, /configure        Windows screensaver configuration flag
  /p <hwnd>             Windows screensaver preview flag
  -root                 Linux XScreenSaver fullscreen mode
  -window-id <id>       Linux XScreenSaver preview window
""")


def main():
    from lumina_saver.multi_monitor import MultiMonitorController

    # Pre-parse help/version before starting Qt event loop
    raw_args = [a.lower() for a in sys.argv[1:]]
    if "-h" in raw_args or "--help" in raw_args or "/?" in raw_args:
        print_help()
        sys.exit(0)
    if "-v" in raw_args or "--version" in raw_args:
        print(f"LuminaSaver version {__version__}")
        sys.exit(0)

    app = QApplication(sys.argv)

    is_screensaver = False
    show_config = False
    force_window_mode = None
    override_prevent_sleep = None

    for arg in raw_args:
        if arg in ("/s", "-s", "--screensaver", "-root"):
            is_screensaver = True
        elif arg in ("/c", "-c", "--config", "--configure", "--settings") or arg.startswith("/c:"):
            show_config = True
        elif arg.startswith("/p") or arg == "-window-id":
            # Screensaver mini-preview pane - exit cleanly
            sys.exit(0)
        elif arg in ("-w", "--windowed"):
            force_window_mode = "windowed"
        elif arg in ("-f", "--fullscreen"):
            force_window_mode = "fullscreen"
        elif arg == "--prevent-sleep":
            override_prevent_sleep = True
        elif arg == "--allow-sleep":
            override_prevent_sleep = False

    config = ConfigManager()
    if force_window_mode:
        config.data["window_mode"] = force_window_mode
    if override_prevent_sleep is not None:
        config.data["prevent_display_sleep"] = override_prevent_sleep

    # Initialize indexer before SettingsDialog so live index & filter match counts are shown immediately
    indexer = MediaIndexer(
        db_path=config.get("cache_db_path"),
        media_dirs=config.media_directories,
        image_exts=config.get("image_extensions"),
        video_exts=config.get("video_extensions"),
    )

    if show_config or (len(sys.argv) == 1 and not is_screensaver):
        dlg = SettingsDialog(config, indexer=indexer)
        if dlg.exec() != QDialog.DialogCode.Accepted and not is_screensaver:
            sys.exit(0)
        # Re-create indexer if user changed folders or extensions in SettingsDialog
        indexer = MediaIndexer(
            db_path=config.get("cache_db_path"),
            media_dirs=config.media_directories,
            image_exts=config.get("image_extensions"),
            video_exts=config.get("video_extensions"),
        )

    # Cleanly exit on terminal Ctrl+C without traceback
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    # If library is empty, do a fast initial scan so there are files to show immediately
    if indexer.get_total_count() == 0:
        print("[Main] Initial media library scan...")
        indexer.scan_directories(
            excluded_subfolders=config.get("excluded_subfolders", []),
            ignore_hidden_files=bool(config.get("ignore_hidden_files", True)),
            ignore_hidden_folders=bool(config.get("ignore_hidden_folders", True)),
            include_subfolders=bool(config.get("include_subfolders", True)),
        )

    # Initialize cross-platform display sleep / screen timeout inhibitor
    sleep_inhibitor = SleepInhibitor(app_name="LuminaSaver", reason="LuminaSaver Slideshow active")
    app._sleep_inhibitor = sleep_inhibitor
    if config.get("prevent_display_sleep", True):
        sleep_inhibitor.inhibit()
    app.aboutToQuit.connect(sleep_inhibitor.release)

    # Opt-in Idle TV Weather Service — ZERO network requests while Idle TV Mode is disabled
    weather_service = None
    if config.get("idle_tv_mode", False) and config.get("idle_tv_show_weather", True):
        weather_service = IdleTvWeatherService(config)
        app._weather_service = weather_service

        def _kick_weather_refresh():
            worker = getattr(app, "_weather_worker", None)
            if worker is not None and worker.isRunning():
                return
            w = WeatherFetchWorker(weather_service, parent=app)
            w.finished_result.connect(
                lambda *_: [p._sync_idle_tv_state() for p in players if hasattr(p, "_sync_idle_tv_state")]
            )
            app._weather_worker = w
            w.start()

        weather_timer = QTimer(app)
        weather_timer.setInterval(IdleTvWeatherService.REFRESH_INTERVAL_MS)
        weather_timer.timeout.connect(_kick_weather_refresh)
        weather_timer.start()
        app._weather_timer = weather_timer

    screens = app.screens()
    mmon_mode = config.get("multi_monitor_mode", "dual_independent")
    players = []

    if (is_screensaver or mmon_mode == "dual_independent") and len(screens) > 1:
        # Launch independent slideshow player on each connected screen!
        print(f"[Main] Launching dual/multi-monitor independent slideshow across {len(screens)} screens.")
        for scr in screens:
            p = PlayerWindow(
                config=config,
                indexer=indexer,
                is_screensaver=is_screensaver,
                target_screen=scr,
                sleep_inhibitor=sleep_inhibitor,
                weather_service=weather_service,
            )
            players.append(p)

        # Set up Interlocked Multi-Monitor Controller
        controller = MultiMonitorController(players=players, config=config, sleep_inhibitor=sleep_inhibitor)
        for p in players:
            p.multi_controller = controller
            p.start()
    else:
        # Single screen mode
        p = PlayerWindow(
            config=config,
            indexer=indexer,
            is_screensaver=is_screensaver,
            target_screen=app.primaryScreen(),
            sleep_inhibitor=sleep_inhibitor,
            weather_service=weather_service,
        )
        players.append(p)
        controller = MultiMonitorController(players=players, config=config, sleep_inhibitor=sleep_inhibitor)
        p.multi_controller = controller
        p.start()

    # Kick initial weather fetch only when opt-in Idle TV Mode + weather are active
    if weather_service is not None:
        QTimer.singleShot(200, _kick_weather_refresh)

    # Start non-blocking background scanner worker to keep index synced
    scanner_worker = ScannerWorker(indexer, config=config)
    app._scanner_worker = scanner_worker
    scanner_worker.start()

    # Auto re-index interval timer if configured
    reindex_mins = int(config.get("auto_reindex_minutes", 15))
    if reindex_mins > 0:
        reindex_timer = QTimer(app)
        reindex_timer.setInterval(reindex_mins * 60 * 1000)
        reindex_timer.timeout.connect(lambda: scanner_worker.start() if not scanner_worker.isRunning() else None)
        reindex_timer.start()
        app._reindex_timer = reindex_timer

    try:
        exit_code = app.exec()
    finally:
        scanner_worker.stop()
        scanner_worker.wait()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
