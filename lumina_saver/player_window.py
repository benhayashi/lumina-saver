import os
import random
import subprocess
import sys
import time
from datetime import datetime
from typing import Any, Dict, Optional

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QDialog, QLabel, QMainWindow, QStackedLayout, QWidget

from lumina_saver.config import ConfigManager
from lumina_saver.exif_reader import ExifReader
from lumina_saver.ff_player import PyAVVideoPlayer
from lumina_saver.idle_tv import (
    HIDDEN_PANEL_STATE,
    IdleTvBackdropComposer,
    IdleTvLayoutPlanner,
    IdleTvWeatherService,
    WeatherFetchWorker,
    build_idle_tv_panel_state,
)
from lumina_saver.indexer import MediaIndexer
from lumina_saver.media_loader import MediaLoader
from lumina_saver.transitions import FadeCurtainWidget, TransitionManager
from lumina_saver.ui_overlay import UIOverlay


class PlayerWindow(QMainWindow):
    """Main media display window for photo & video slideshow with multi-monitor, HUD, & Idle TV support."""

    def __init__(
        self,
        config: ConfigManager,
        indexer: MediaIndexer,
        is_screensaver: bool = False,
        target_screen=None,
        sleep_inhibitor=None,
        weather_service: Optional[IdleTvWeatherService] = None,
    ):
        super().__init__()
        self.config = config
        self.indexer = indexer
        self.is_screensaver = is_screensaver
        self.target_screen = target_screen
        self.sleep_inhibitor = sleep_inhibitor
        self.weather_service = weather_service

        self.current_media: Optional[Dict[str, Any]] = None
        self.current_raw_pixmap: Optional[QPixmap] = None
        self.current_pil_image = None
        self.current_layout = "contain"
        self.is_paused = False
        self.mouse_pos: Optional[QPoint] = None
        self.mpv_player = None
        self.qt_player = None
        self.audio_output = None
        self.qvideo_widget = None
        self.multi_controller = None
        self._last_nav_manual = False
        self._pending_manual = False
        self._weather_worker: Optional[WeatherFetchWorker] = None
        self._idle_weather_timer: Optional[QTimer] = None

        self._init_window()
        self._init_video_player()
        self._init_timers()
        self._sync_idle_tv_state()

    def _init_window(self):
        self.setWindowTitle("LuminaSaver Slideshow")
        bg_color = str(self.config.get("background_color", "#000000") or "#000000")
        self.setStyleSheet(f"background-color: {bg_color};")

        if self.target_screen:
            self.setScreen(self.target_screen)

        # Central widget with stacked layout for smooth image transitions
        self.central_widget = QWidget(self)
        self.setCentralWidget(self.central_widget)

        self.layout = QStackedLayout(self.central_widget)
        self.layout.setStackingMode(QStackedLayout.StackingMode.StackAll)

        # Layer 0 & Layer 1 Image Labels for Crossfading & FFmpeg frame display
        self.img_label1 = QLabel(self)
        self.img_label1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label1.setStyleSheet(f"background-color: {bg_color};")

        self.img_label2 = QLabel(self)
        self.img_label2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label2.setStyleSheet(f"background-color: {bg_color};")
        self.img_label2.hide()

        self.layout.addWidget(self.img_label1)
        self.layout.addWidget(self.img_label2)
        self.active_label_idx = 0

        # Dedicated QVideoWidget for QtMultimedia (direct member of stacked layout)
        self.qvideo_widget = QVideoWidget(self)
        self.qvideo_widget.setStyleSheet(f"background-color: {bg_color};")
        self.qvideo_widget.hide()
        self.layout.addWidget(self.qvideo_widget)

        # Fade-to-Black Curtain child of central_widget:
        # paints above media layers and always below self.overlay (child of QMainWindow)
        self.fade_curtain = FadeCurtainWidget(self.central_widget, bg_color=bg_color)
        self.fade_curtain.setGeometry(self.central_widget.rect())

        # HUD Overlay Widget
        self.overlay = UIOverlay(self)
        self.overlay.raise_()
        self.overlay.apply_config(self.config)

        win_mode = self.config.get("window_mode", "fullscreen")
        if self.is_screensaver or win_mode == "fullscreen":
            self.setCursor(Qt.CursorShape.BlankCursor)
            if self.target_screen:
                geo = self.target_screen.geometry()
                self.setGeometry(geo)
                self.showFullScreen()
            else:
                self.showFullScreen()
        else:  # Windowed mode
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.resize(1280, 720)
            if self.target_screen:
                geo = self.target_screen.geometry()
                self.move(geo.x() + 50, geo.y() + 50)
            self.show()

    def _init_video_player(self):
        """Initializes MPV engine, QtMultimedia QMediaPlayer, or PyAV FFmpeg fallback."""
        import ctypes
        import ctypes.util

        # Initialize PyAV FFmpeg software decoder (Guaranteed fallback)
        self.ff_player = PyAVVideoPlayer(target_label=self.img_label1, parent=self)
        self.ff_player.finished.connect(self.next_media)

        has_libmpv_dll = False
        try:
            if sys.platform == "win32":
                ctypes.cdll.LoadLibrary("mpv-1.dll")
                has_libmpv_dll = True
            else:
                lib = ctypes.util.find_library("mpv")
                has_libmpv_dll = (lib is not None)
        except Exception:
            has_libmpv_dll = False

        if has_libmpv_dll:
            try:
                import mpv
                wid = int(self.qvideo_widget.winId())
                self.mpv_player = mpv.MPV(
                    wid=str(wid),
                    vo="gpu",
                    hwdec="auto",
                    keep_open="yes",
                    idle="yes",
                )
                print("[Player] libmpv engine active with hardware decoding.")
                return
            except Exception as e:
                print(f"[Player] mpv init failed despite DLL: {e}")

        # QtMultimedia QMediaPlayer engine
        try:
            self.audio_output = QAudioOutput(self)
            self.qt_player = QMediaPlayer(self)
            self.qt_player.setVideoOutput(self.qvideo_widget)
            self.qt_player.setAudioOutput(self.audio_output)
            self.qt_player.mediaStatusChanged.connect(self._on_qt_media_status_changed)
            self.qt_player.durationChanged.connect(self._on_qt_duration_changed)
            self.qt_player.errorOccurred.connect(self._on_qt_media_error)
            print("[Player] QtMultimedia QMediaPlayer engine active (H.264 & HEVC ready).")
        except Exception as e:
            print(f"[Player] QtMultimedia video engine error: {e}")

    def _init_timers(self):
        # Timer for slide advance
        self.slide_timer = QTimer(self)
        self.slide_timer.timeout.connect(self.next_media)

        # Timer for progress bar UI update
        self.progress_timer = QTimer(self)
        self.progress_timer.setInterval(50)
        self.progress_timer.timeout.connect(self._update_progress_bar)

        # 1-second Idle TV HUD tick (value-equality dirty check avoids redundant repaints)
        self._idle_hud_timer = QTimer(self)
        self._idle_hud_timer.setInterval(1000)
        self._idle_hud_timer.timeout.connect(self._sync_idle_tv_state)

        self.slide_start_time = time.time()
        self.current_duration = self.config.image_duration

    def _sync_idle_tv_state(self):
        if self.config.get("idle_tv_mode", False):
            weather = self.weather_service.latest if self.weather_service else None
            state = build_idle_tv_panel_state(self.config, weather, datetime.now())
            self.overlay.set_idle_tv_state(state)
            if not self._idle_hud_timer.isActive():
                self._idle_hud_timer.start()
        else:
            self.overlay.set_idle_tv_state(HIDDEN_PANEL_STATE)
            self._idle_hud_timer.stop()

    def _apply_background_color(self):
        bg_color = str(self.config.get("background_color", "#000000") or "#000000")
        self.setStyleSheet(f"background-color: {bg_color};")
        self.img_label1.setStyleSheet(f"background-color: {bg_color};")
        self.img_label2.setStyleSheet(f"background-color: {bg_color};")
        self.qvideo_widget.setStyleSheet(f"background-color: {bg_color};")
        self.fade_curtain.set_color(bg_color)

    def _container_size(self):
        size = self.central_widget.size()
        if size.width() <= 0 or size.height() <= 0:
            size = self.size()
        return size

    def _render_current_to_label(self, label: QLabel):
        size = self._container_size()
        cw, ch = size.width(), size.height()
        if cw <= 0 or ch <= 0:
            return

        if self.current_pil_image is not None:
            stretch = bool(self.config.get("stretch_small_images", False))
            composed = IdleTvBackdropComposer.compose_for_layout(
                self.current_pil_image,
                cw,
                ch,
                self.current_layout,
                stretch_small=stretch,
            )
            pm = MediaLoader.pil_to_pixmap(composed)
            if pm is not None and not pm.isNull():
                label.setPixmap(pm)
                return

        if self.current_raw_pixmap is not None and not self.current_raw_pixmap.isNull():
            mode = (
                Qt.AspectRatioMode.KeepAspectRatioByExpanding
                if self.current_layout == "cover"
                else Qt.AspectRatioMode.KeepAspectRatio
            )
            scaled = self.current_raw_pixmap.scaled(size, mode, Qt.TransformationMode.SmoothTransformation)
            label.setPixmap(scaled)

    def _compute_image_duration(self) -> float:
        if self.config.get("idle_tv_mode", False):
            return max(1.0, float(self.config.get("idle_tv_interval_seconds", 120)))
        min_d = max(1.0, float(self.config.get("image_duration", 6.0)))
        if self.config.get("variable_duration", False):
            max_d = max(min_d, float(self.config.get("image_duration_max", min_d)))
            return random.uniform(min_d, max_d)
        return min_d

    def _filter_kwargs(self) -> Dict[str, Any]:
        size = self._container_size()
        idle_tv = bool(self.config.get("idle_tv_mode", False))
        include_vids = bool(self.config.get("idle_tv_include_videos", False))
        return {
            "min_res": self.config.get("min_resolution", "none"),
            "orientation": self.config.get("orientation_filter", "all"),
            "min_aspect_ratio": float(self.config.get("min_aspect_ratio", 0.0)),
            "max_aspect_ratio": float(self.config.get("max_aspect_ratio", 0.0)),
            "monitor_width": size.width(),
            "monitor_height": size.height(),
            "images_only": idle_tv and not include_vids,
        }

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "fade_curtain") and self.fade_curtain:
            self.fade_curtain.setGeometry(self.central_widget.rect())
        if hasattr(self, "overlay") and self.overlay:
            self.overlay.setGeometry(self.rect())

        # Dynamically re-compose/rescale active photo if window geometry changes
        if self.current_pil_image is not None or (
            self.current_raw_pixmap is not None and not self.current_raw_pixmap.isNull()
        ):
            active_label = self.img_label2 if self.active_label_idx == 1 else self.img_label1
            self._render_current_to_label(active_label)

    def start(self):
        """Start media slideshow loop asynchronously after window geometry is fully settled."""
        QTimer.singleShot(100, self.next_media)

    def next_media(self, manual: Optional[bool] = None):
        if manual is None:
            manual = self._pending_manual
        self._pending_manual = False
        self._last_nav_manual = bool(manual)

        fk = self._filter_kwargs()
        order = self.config.get("display_order", "random")
        last_id = self.config.get("last_sequential_id", 0)
        sort_by = self.config.get("sequential_sort_by", "path")

        media = self.indexer.get_next_media(
            display_order=order,
            last_id=last_id,
            sort_by=sort_by,
            **fk,
        )
        if media:
            if order == "sequential" and "id" in media:
                self.config.set("last_sequential_id", media["id"])
            self.display_media(media)

    def previous_media(self, manual: Optional[bool] = None):
        if manual is None:
            manual = self._pending_manual
        self._pending_manual = False
        self._last_nav_manual = bool(manual)

        media = self.indexer.get_previous_media()
        if media:
            self.display_media(media)

    def skip_folder(self):
        self._last_nav_manual = True
        current_folder = self.current_media.get("folder_path") if self.current_media else None
        fk = self._filter_kwargs()
        order = self.config.get("display_order", "random")
        last_id = self.config.get("last_sequential_id", 0)
        sort_by = self.config.get("sequential_sort_by", "path")

        media = self.indexer.get_next_media(
            display_order=order,
            last_id=last_id,
            skip_folder=current_folder,
            sort_by=sort_by,
            **fk,
        )
        if media:
            self.display_media(media)

    def display_media(self, media: Dict[str, Any]):
        self.current_media = media
        file_path = media["file_path"]
        media_type = media["media_type"]

        if self.sleep_inhibitor:
            self.sleep_inhibitor.heartbeat_ping()

        if media_type == "image":
            self._display_image(file_path)
        elif media_type == "video":
            self._display_video(file_path)

    def _reject_current_media(self, reason: str, delay_ms: int = 0):
        print(reason)
        if self.indexer.history_stack and self.indexer.history_index >= 0:
            self.indexer.history_stack.pop(self.indexer.history_index)
            self.indexer.history_index -= 1
        QTimer.singleShot(delay_ms, self.next_media)

    def _passes_post_load_gates(self, file_path: str, w: int, h: int) -> bool:
        fk = self._filter_kwargs()
        orient = self.indexer._resolve_orientation(
            fk["orientation"], fk["monitor_width"], fk["monitor_height"]
        )
        if orient == "landscape" and w <= h:
            self._reject_current_media(
                f"[Player] Discarding non-landscape image ({w}x{h}) in landscape-only mode: {file_path}"
            )
            return False
        if orient == "portrait" and h <= w:
            self._reject_current_media(
                f"[Player] Discarding non-portrait image ({w}x{h}) in portrait-only mode: {file_path}"
            )
            return False
        if orient == "square" and w != h:
            self._reject_current_media(
                f"[Player] Discarding non-square image ({w}x{h}) in square-only mode: {file_path}"
            )
            return False
        if orient == "custom_ratio" and h > 0:
            ar = w / h
            min_ar = fk["min_aspect_ratio"]
            max_ar = fk["max_aspect_ratio"]
            if (min_ar > 0 and ar < min_ar) or (max_ar > 0 and ar > max_ar):
                self._reject_current_media(
                    f"[Player] Discarding image with aspect ratio {ar:.2f} outside [{min_ar}, {max_ar}]: {file_path}"
                )
                return False

        min_res = fk["min_res"]
        max_d = max(w, h)
        if (
            (min_res == "720p" and max_d < 1280)
            or (min_res == "1080p" and max_d < 1920)
            or (min_res == "4k" and max_d < 3840)
        ):
            self._reject_current_media(
                f"[Player] Discarding low-resolution image ({w}x{h}) for min_res {min_res}: {file_path}"
            )
            return False
        return True

    def _display_image(self, file_path: str):
        # Stop all video engines if playing
        if self.mpv_player:
            try:
                self.mpv_player.stop()
            except Exception:
                pass
        if self.qt_player:
            try:
                self.qt_player.stop()
            except Exception:
                pass
        if self.ff_player:
            self.ff_player.stop()

        pil_img = MediaLoader.load_pil_image(file_path)
        if pil_img is not None:
            w, h = pil_img.width, pil_img.height
            pixmap = None
        else:
            pixmap = MediaLoader.load_image_pixmap(file_path)
            if not pixmap:
                self._reject_current_media(
                    f"[Player] Could not render image {file_path}. Skipping...",
                    delay_ms=50,
                )
                return
            w, h = pixmap.width(), pixmap.height()

        # Update SQLite with true rendered dimensions
        if self.current_media and self.current_media.get("id"):
            media_id = self.current_media["id"]
            self.indexer.update_media_dimensions(media_id, w, h)
            self.current_media["width"] = w
            self.current_media["height"] = h

        # Strict post-load orientation, aspect ratio & resolution gates
        if not self._passes_post_load_gates(file_path, w, h):
            return

        is_first_photo = self.current_pil_image is None and self.current_raw_pixmap is None

        # Choose layout: Idle TV smart planner vs standard image_fit_mode
        size = self._container_size()
        idle_tv = bool(self.config.get("idle_tv_mode", False))
        if idle_tv:
            layout = IdleTvLayoutPlanner.plan(
                self.config.get("idle_tv_fill_mode", "smart"),
                w,
                h,
                size.width(),
                size.height(),
                is_video=False,
            )
        else:
            fit_mode = str(self.config.get("image_fit_mode", "contain") or "contain").lower()
            layout = "contain_with_backdrop" if fit_mode == "blur" else fit_mode

        self.current_pil_image = pil_img
        self.current_raw_pixmap = pixmap
        self.current_layout = layout
        self.current_duration = self._compute_image_duration()

        # Prepare metadata before swap
        fk = self._filter_kwargs()
        meta = ExifReader.extract_metadata(file_path)
        total_count = self.current_media.get("total_count") or self.indexer.get_total_count(**fk)
        current_idx = self.current_media.get("display_index", self.indexer.history_index + 1)

        target_idx = 1 if self.active_label_idx == 0 else 0
        current_label = self.img_label1 if self.active_label_idx == 0 else self.img_label2
        next_label = self.img_label2 if self.active_label_idx == 0 else self.img_label1

        # Pre-render composed image before transition swap
        self._render_current_to_label(next_label)

        def _commit_swap():
            self.qvideo_widget.hide()
            current_label.hide()
            next_label.show()
            next_label.raise_()
            self.overlay.update_metadata(meta, current_idx, total_count)
            self._sync_idle_tv_state()
            self.active_label_idx = target_idx

        def _start_timers():
            self.slide_start_time = time.time()
            if not self.is_paused:
                self.slide_timer.start(int(self.current_duration * 1000))
                self.progress_timer.start()

        trans_type = str(self.config.get("transition_type", "fade_to_black") or "fade_to_black").lower()
        if idle_tv:
            trans_duration_ms = int(self.config.get("idle_tv_fade_ms", 1800))
            use_fade = True
        else:
            trans_duration_ms = int(
                self.config.get(
                    "transition_duration_ms",
                    int(float(self.config.get("transition_duration", 1.2)) * 1000),
                )
            )
            use_fade = trans_type in ("fade_to_black", "fade")

        skip_transition = (
            is_first_photo
            or trans_duration_ms <= 0
            or (not idle_tv and trans_type == "none")
            or (self._last_nav_manual and not bool(self.config.get("transition_on_manual_nav", False)))
        )

        if skip_transition:
            self.fade_curtain.cancel_transition()
            self.fade_curtain.set_curtain_opacity(0.0)
            _commit_swap()
            _start_timers()
        elif use_fade:
            self.slide_timer.stop()
            self.progress_timer.stop()
            TransitionManager.apply_fade_to_black(
                self.fade_curtain,
                swap_callback=_commit_swap,
                duration_ms=trans_duration_ms,
                on_complete=_start_timers,
            )
        else:
            self.fade_curtain.cancel_transition()
            self.fade_curtain.set_curtain_opacity(0.0)
            self.qvideo_widget.hide()
            self.overlay.update_metadata(meta, current_idx, total_count)
            self._sync_idle_tv_state()
            TransitionManager.apply_crossfade(current_label, next_label, duration_ms=trans_duration_ms)
            self.active_label_idx = target_idx
            _start_timers()

    def _display_video(self, file_path: str):
        if self.ff_player:
            self.ff_player.stop()

        self.fade_curtain.cancel_transition()
        self.fade_curtain.set_curtain_opacity(0.0)

        # Hide image display labels
        self.img_label1.hide()
        self.img_label2.hide()
        self.current_pil_image = None
        self.current_raw_pixmap = None

        duration_mode = self.config.get("video_duration_mode", "full")
        if duration_mode == "photo_duration":
            self.current_duration = float(self.config.image_duration)
        elif duration_mode == "custom":
            self.current_duration = float(self.config.get("max_video_duration_seconds", 180))
        else:  # "full"
            self.current_duration = 3600.0  # Let video end naturally

        fk = self._filter_kwargs()
        meta = ExifReader.extract_metadata(file_path)
        total_count = self.current_media.get("total_count") or self.indexer.get_total_count(**fk)
        current_idx = self.current_media.get("display_index", self.indexer.history_index + 1)
        self.overlay.update_metadata(meta, current_idx, total_count)
        self._sync_idle_tv_state()

        self.slide_start_time = time.time()
        if not self.is_paused:
            self.slide_timer.start(int(self.current_duration * 1000))
            self.progress_timer.start()

        mute = self.config.get("mute_videos", False)

        if self.mpv_player:
            self.qvideo_widget.show()
            self.qvideo_widget.raise_()
            try:
                self.mpv_player.mute = mute
                self.mpv_player.play(file_path)
                return
            except Exception as e:
                print(f"[Player] Failed to play video via mpv: {e}")

        if self.qt_player:
            self.qvideo_widget.show()
            self.qvideo_widget.raise_()
            try:
                self.audio_output.setVolume(0.0 if mute else 1.0)
                self.qt_player.stop()
                self.qt_player.setSource(QUrl.fromLocalFile(file_path))
                self.qt_player.play()
                print(f"[Player] Playing video via QtMultimedia: {os.path.basename(file_path)}")
                return
            except Exception as e:
                print(f"[Player] QMediaPlayer error playing {file_path}: {e}")

        self._play_video_with_pyav(file_path)

    def _play_video_with_pyav(self, file_path: str):
        self.qvideo_widget.hide()
        self.img_label2.hide()
        self.img_label1.show()
        self.img_label1.raise_()
        print(f"[Player] Falling back to FFmpeg PyAV player for {os.path.basename(file_path)}")
        if not self.ff_player.load_and_play(file_path):
            self._reject_current_media(f"[Player] Could not play video {file_path}. Skipping...", delay_ms=500)
        elif self.is_paused:
            self.ff_player.pause()

    def _on_qt_duration_changed(self, duration_ms: int):
        if duration_ms > 0:
            dur_sec = duration_ms / 1000.0
            max_sec = float(self.config.get("max_video_duration_seconds", 180))
            self.current_duration = min(dur_sec, max_sec)
            print(f"[Player] Video duration detected: {dur_sec:.1f}s")
            if not self.is_paused:
                self.slide_timer.start(int(self.current_duration * 1000))

    def _on_qt_media_status_changed(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            print("[Player] Video finished playing. Advancing to next media.")
            self.next_media()

    def _on_qt_media_error(self, error, error_string):
        print(f"[Player] QtMultimedia video error ({error}): {error_string}. Switching to FFmpeg engine.")
        if self.current_media and self.current_media["media_type"] == "video" and not self.ff_player.is_playing:
            self._play_video_with_pyav(self.current_media["file_path"])

    def _update_progress_bar(self):
        if self.is_paused or self.current_duration <= 0:
            return
        elapsed = time.time() - self.slide_start_time
        pct = min(100, int((elapsed / self.current_duration) * 100))
        self.overlay.progress_bar.setValue(pct)

    def toggle_pause(self):
        self.is_paused = not self.is_paused
        self.overlay.set_paused(self.is_paused)

        if self.is_paused:
            self.slide_timer.stop()
            self.progress_timer.stop()
            if self.mpv_player:
                self.mpv_player.pause = True
            if self.qt_player:
                self.qt_player.pause()
            if self.ff_player:
                self.ff_player.pause()
        else:
            remaining = max(500, int((self.current_duration - (time.time() - self.slide_start_time)) * 1000))
            self.slide_timer.start(remaining)
            self.progress_timer.start()
            if self.mpv_player:
                self.mpv_player.pause = False
            if self.qt_player and not self.ff_player.is_playing:
                self.qt_player.play()
            if self.ff_player:
                self.ff_player.resume()

    def toggle_display_order(self):
        cur = self.config.get("display_order", "random")
        nxt = "sequential" if cur == "random" else "random"
        self.config.set("display_order", nxt)
        label = "Order: Random (Shuffle)" if nxt == "random" else "Order: Sequential"
        self.overlay.show_temporary_message(label)

    def reload_runtime_settings(self):
        """Re-applies colors, HUD style, sleep inhibitor, and Idle TV state after editing Settings live."""
        self._apply_background_color()
        self.overlay.apply_config(self.config)

        if self.sleep_inhibitor:
            if self.config.get("prevent_display_sleep", True):
                self.sleep_inhibitor.inhibit()
            else:
                self.sleep_inhibitor.release()

        if self.config.get("idle_tv_mode", False) and self.config.get("idle_tv_show_weather", True):
            if self.weather_service is None:
                self.weather_service = IdleTvWeatherService(self.config)
            if self.weather_service.latest is None and (
                self._weather_worker is None or not self._weather_worker.isRunning()
            ):
                self._weather_worker = WeatherFetchWorker(self.weather_service, parent=self)
                self._weather_worker.finished_result.connect(lambda *_: self._sync_idle_tv_state())
                self._weather_worker.start()

        self._sync_idle_tv_state()
        if self.current_pil_image is not None or (
            self.current_raw_pixmap is not None and not self.current_raw_pixmap.isNull()
        ):
            active_label = self.img_label2 if self.active_label_idx == 1 else self.img_label1
            self._render_current_to_label(active_label)

    def open_settings_live(self):
        from lumina_saver.settings_dialog import SettingsDialog

        was_paused = self.is_paused
        if not was_paused:
            self.toggle_pause()

        dlg = SettingsDialog(
            self.config,
            indexer=self.indexer,
            parent=self,
            launched_from_player=True,
        )
        dlg.exec()

        if self.multi_controller and len(self.multi_controller.players) > 1:
            for p in self.multi_controller.players:
                if hasattr(p, "reload_runtime_settings"):
                    p.reload_runtime_settings()
        else:
            self.reload_runtime_settings()

        if not was_paused and self.is_paused:
            self.toggle_pause()

    def open_current_file_location(self):
        if not self.current_media:
            return
        path = self.current_media["file_path"]
        if os.path.exists(path):
            if sys.platform == "win32":
                subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(path)])

    def keyPressEvent(self, event):
        if hasattr(self, "multi_controller") and self.multi_controller:
            if self.multi_controller.handle_key_event(event, self):
                return

        key = event.key()
        only_esc = bool(self.config.get("only_escape_exits", False))

        if key == Qt.Key.Key_Escape:
            self.close()
        elif key == Qt.Key.Key_Q and not only_esc:
            self.close()
        elif key == Qt.Key.Key_S:
            self.open_settings_live()
        elif key == Qt.Key.Key_Space:
            self.toggle_pause()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_N):
            self.next_media(manual=True)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_P):
            self.previous_media(manual=True)
        elif key == Qt.Key.Key_Up:
            self.skip_folder()
        elif key == Qt.Key.Key_Down:
            for _ in range(10):
                self.indexer.get_next_media(**self._filter_kwargs())
            self.next_media(manual=True)
        elif key == Qt.Key.Key_O:
            mode = self.overlay.cycle_overlay_mode()
            self.overlay.show_temporary_message(f"HUD: {mode.capitalize()}")
        elif key == Qt.Key.Key_F:
            shown = self.overlay.toggle_filename()
            self.overlay.show_temporary_message("Filename: On" if shown else "Filename: Off")
        elif key == Qt.Key.Key_M:
            shown = self.overlay.toggle_metadata()
            self.overlay.show_temporary_message("Metadata: On" if shown else "Metadata: Off")
        elif key == Qt.Key.Key_T:
            cmode = self.overlay.cycle_clock_mode()
            self.overlay.show_temporary_message(f"Clock: {cmode.capitalize()}")
        elif key == Qt.Key.Key_R:
            self.toggle_display_order()
        elif key == Qt.Key.Key_E:
            self.open_current_file_location()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if not self.is_screensaver and bool(self.config.get("browse_with_mouse", False)):
            if event.button() == Qt.MouseButton.LeftButton:
                self.next_media(manual=True)
                return
            elif event.button() == Qt.MouseButton.RightButton:
                self.previous_media(manual=True)
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.is_screensaver:
            sens = str(self.config.get("mouse_sensitivity", "medium") or "medium").lower()
            if sens != "none":
                thresholds = {"high": 5, "medium": 15, "low": 50}
                threshold = thresholds.get(sens, 15)
                if self.mouse_pos is None:
                    self.mouse_pos = event.globalPosition().toPoint()
                else:
                    diff = (event.globalPosition().toPoint() - self.mouse_pos).manhattanLength()
                    if diff > threshold:
                        self.close()
        super().mouseMoveEvent(event)

    def closeEvent(self, event):
        self.fade_curtain.cancel_transition()
        self._idle_hud_timer.stop()
        if self.sleep_inhibitor:
            try:
                self.sleep_inhibitor.release()
            except Exception:
                pass
        if self.mpv_player:
            try:
                self.mpv_player.terminate()
            except Exception:
                pass
        super().closeEvent(event)
