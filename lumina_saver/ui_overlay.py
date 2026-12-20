"""Unified RPS 5-style HUD overlay and Idle TV ambient corner renderer for LuminaSaver."""

from __future__ import annotations

import math
import time
from datetime import datetime
from typing import Any, Dict, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from lumina_saver.idle_tv import HIDDEN_PANEL_STATE, IdleTvPanelState

HUD_STYLES = (
    "white_shadow",
    "white_plain",
    "black_plain",
    "frosted_dark",
    "frosted_light",
)


def _format_clock_string(now: datetime, fmt: str) -> str:
    """Formats a clock string cross-platform, supporting both strftime and common .NET tokens."""
    pattern = (fmt or "%H:%M").strip()
    if "%" in pattern:
        try:
            return now.strftime(pattern)
        except Exception:
            return f"{now.hour:02d}:{now.minute:02d}"

    # Translate common .NET format tokens cleanly without platform-specific %-I / %#I
    hour_12 = str(now.hour % 12 or 12)
    ampm = "AM" if now.hour < 12 else "PM"
    replacements = [
        ("yyyy", f"{now.year:04d}"),
        ("MMMM", now.strftime("%B")),
        ("dddd", now.strftime("%A")),
        ("HH", f"{now.hour:02d}"),
        ("hh", f"{now.hour % 12 or 12:02d}"),
        ("mm", f"{now.minute:02d}"),
        ("ss", f"{now.second:02d}"),
        ("dd", f"{now.day:02d}"),
        ("tt", ampm),
        ("h", hour_12),
    ]
    out = pattern
    for token, value in replacements:
        if token in out:
            out = out.replace(token, value)
    return out


class StyledHudCard(QFrame):
    """Lightweight HUD container that switches cleanly between box-free text and frosted pills."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("hudContainer")
        self.setStyleSheet("QFrame#hudContainer { background: transparent; border: none; }")


class ToastPill(QFrame):
    """Rounded translucent pill used for transient notifications and paused status."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("toastPill")
        self.setStyleSheet("""
            QFrame#toastPill {
                background-color: rgba(14, 14, 18, 220);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 10px;
                padding: 8px 18px;
            }
            QLabel {
                color: #f8fafc;
                background: transparent;
                border: none;
            }
        """)


def _apply_shadow(widget: QWidget, enabled: bool) -> None:
    if enabled:
        eff = QGraphicsDropShadowEffect(widget)
        eff.setBlurRadius(6)
        eff.setOffset(1.5, 1.5)
        eff.setColor(QColor(0, 0, 0, 180))
        widget.setGraphicsEffect(eff)
    else:
        widget.setGraphicsEffect(None)


def draw_weather_icon(
    painter: QPainter,
    kind: str,
    is_day: bool,
    x: float,
    y: float,
    s: float,
) -> None:
    """Draws crisp vector weather icons matching RPS 5's IdleTvPanelRenderer."""
    painter.save()
    painter.translate(x, y)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    white = QColor(255, 255, 255)
    sun_color = QColor(255, 214, 74)
    bolt_color = QColor(255, 224, 102)
    rain_color = QColor(150, 205, 255)

    white_pen = QPen(white, max(1.5, s * 0.055))
    white_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    rain_pen = QPen(rain_color, max(1.5, s * 0.06))
    rain_pen.setCapStyle(Qt.PenCapStyle.RoundCap)

    def _draw_sun(cx: float, cy: float, r: float) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sun_color)
        painter.drawEllipse(QRectF(s * (cx - r), s * (cy - r), s * r * 2, s * r * 2))
        ray_pen = QPen(sun_color, max(1.5, s * 0.05))
        ray_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(ray_pen)
        for i in range(8):
            angle = i * math.pi / 4.0
            x1 = s * (cx + math.cos(angle) * (r + 0.07))
            y1 = s * (cy + math.sin(angle) * (r + 0.07))
            x2 = s * (cx + math.cos(angle) * (r + 0.17))
            y2 = s * (cy + math.sin(angle) * (r + 0.17))
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def _draw_moon(cx: float = 0.5, cy: float = 0.5) -> None:
        r = 0.30
        outer = QPainterPath()
        outer.addEllipse(QRectF(s * (cx - r), s * (cy - r), s * r * 2, s * r * 2))
        cut = QPainterPath()
        cut.addEllipse(QRectF(s * (cx - r + 0.20), s * (cy - r - 0.08), s * r * 2, s * r * 2))
        crescent = outer.subtracted(cut)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(white)
        painter.drawPath(crescent)

    def _draw_cloud(ox: float, oy: float, scale: float) -> None:
        cs = s * scale
        cloud = QPainterPath()
        cloud.addEllipse(QRectF(s * ox + cs * 0.12, s * oy + cs * 0.34, cs * 0.42, cs * 0.42))
        cloud.addEllipse(QRectF(s * ox + cs * 0.34, s * oy + cs * 0.20, cs * 0.44, cs * 0.44))
        cloud.addEllipse(QRectF(s * ox + cs * 0.56, s * oy + cs * 0.38, cs * 0.34, cs * 0.38))
        cloud.addRoundedRect(QRectF(s * ox + cs * 0.20, s * oy + cs * 0.50, cs * 0.62, cs * 0.26), cs * 0.12, cs * 0.12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(white)
        painter.drawPath(cloud)

    k = (kind or "cloudy").lower()
    if k == "clear":
        if is_day:
            _draw_sun(0.5, 0.5, 0.20)
        else:
            _draw_moon(0.5, 0.5)
    elif k == "partly_cloudy":
        if is_day:
            _draw_sun(0.36, 0.36, 0.15)
        else:
            _draw_moon(0.68, 0.30)
        _draw_cloud(0.12, 0.12, 0.80)
    elif k == "fog":
        _draw_cloud(0.0, -0.12, 0.90)
        painter.setPen(white_pen)
        painter.drawLine(QPointF(s * 0.20, s * 0.72), QPointF(s * 0.80, s * 0.72))
        painter.drawLine(QPointF(s * 0.28, s * 0.86), QPointF(s * 0.72, s * 0.86))
    elif k == "drizzle":
        _draw_cloud(0.0, -0.10, 0.95)
        painter.setPen(rain_pen)
        for fx in (0.34, 0.52, 0.70):
            painter.drawLine(QPointF(s * fx, s * 0.70), QPointF(s * (fx - 0.03), s * 0.78))
    elif k == "rain":
        _draw_cloud(0.0, -0.12, 0.95)
        painter.setPen(rain_pen)
        for fx in (0.34, 0.52, 0.70):
            painter.drawLine(QPointF(s * fx, s * 0.68), QPointF(s * (fx - 0.06), s * 0.86))
    elif k == "snow":
        _draw_cloud(0.0, -0.12, 0.95)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(white)
        for fx in (0.32, 0.50, 0.68):
            painter.drawEllipse(QRectF(s * fx - s * 0.04, s * 0.78 - s * 0.04, s * 0.08, s * 0.08))
    elif k == "thunder":
        _draw_cloud(0.0, -0.14, 0.95)
        bolt = QPainterPath()
        bolt.moveTo(s * 0.54, s * 0.58)
        bolt.lineTo(s * 0.38, s * 0.82)
        bolt.lineTo(s * 0.50, s * 0.82)
        bolt.lineTo(s * 0.44, s * 0.98)
        bolt.lineTo(s * 0.66, s * 0.72)
        bolt.lineTo(s * 0.54, s * 0.72)
        bolt.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bolt_color)
        painter.drawPath(bolt)
    else:  # cloudy
        _draw_cloud(0.0, 0.0, 1.0)

    painter.restore()


def draw_idle_tv_panel(
    painter: QPainter,
    width: int,
    height: int,
    state: IdleTvPanelState,
    ui_scale: float = 1.0,
) -> None:
    """Renders the Idle TV corner clock, date, weather icon, and radial corner scrim."""
    if state is None or not state.visible or width <= 0 or height <= 0:
        return

    w = float(width)
    h = float(height)
    scale = ui_scale if ui_scale > 0 else 1.0
    unit = max(13.0, (h / 54.0) * scale)
    margin = unit * 1.9
    shift_x = (state.shift_x / 1000.0) * h
    shift_y = (state.shift_y / 1000.0) * h

    # 1) Localized radial corner vignette scrim (avoids linear gradient seam lines)
    if state.scrim:
        rx = w * 0.62
        ry = h * 0.52
        cx = w if state.align_right else 0.0
        cy = h

        painter.save()
        painter.translate(cx, cy)
        painter.scale(rx, ry)
        grad = QRadialGradient(QPointF(0.0, 0.0), 1.0)
        grad.setColorAt(0.0, QColor(0, 0, 0, 175))
        grad.setColorAt(0.55, QColor(0, 0, 0, 95))
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(0.0, 0.0), 1.0, 1.0)
        painter.restore()

    time_font = QFont("Segoe UI", -1, QFont.Weight.Light)
    time_font.setPixelSize(max(24, int(round(unit * 3.7))))
    line_font = QFont("Segoe UI", -1, QFont.Weight.Normal)
    line_font.setPixelSize(max(14, int(round(unit * 1.2))))

    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

    fm_time = painter.fontMetrics()
    painter.setFont(time_font)
    fm_time = painter.fontMetrics()
    time_h = fm_time.height() if state.time_text else 0.0

    painter.setFont(line_font)
    fm_line = painter.fontMetrics()
    line_h = fm_line.height()
    gap = unit * 0.25

    total_h = time_h
    if state.date_text:
        total_h += line_h + gap
    if state.weather_text:
        total_h += line_h * 1.25 + gap

    y = h - margin - total_h + shift_y
    edge_x = (w - margin if state.align_right else margin) + shift_x
    shadow_d = max(1.0, unit * 0.07)

    def _draw_shadow_text(text: str, font: QFont, tx: float, baseline_y: float) -> None:
        painter.setFont(font)
        painter.setPen(QColor(0, 0, 0, 155))
        painter.drawText(QPointF(tx + shadow_d, baseline_y + shadow_d), text)
        painter.setPen(QColor(255, 255, 255, 255))
        painter.drawText(QPointF(tx, baseline_y), text)

    if state.time_text:
        painter.setFont(time_font)
        tw = painter.fontMetrics().horizontalAdvance(state.time_text)
        tx = edge_x - tw if state.align_right else edge_x
        _draw_shadow_text(state.time_text, time_font, tx, y + fm_time.ascent())
        y += time_h

    if state.date_text:
        y += gap
        painter.setFont(line_font)
        tw = painter.fontMetrics().horizontalAdvance(state.date_text)
        tx = edge_x - tw if state.align_right else edge_x
        _draw_shadow_text(state.date_text, line_font, tx, y + fm_line.ascent())
        y += line_h

    if state.weather_text:
        y += gap
        row_h = line_h * 1.25
        icon_size = row_h * 0.95
        painter.setFont(line_font)
        text_w = painter.fontMetrics().horizontalAdvance(state.weather_text)
        icon_pad = (icon_size + unit * 0.5) if state.weather_icon else 0.0
        row_w = icon_pad + text_w
        rx_pos = edge_x - row_w if state.align_right else edge_x

        if state.weather_icon:
            draw_weather_icon(
                painter,
                state.weather_icon,
                state.is_day,
                rx_pos,
                y + (row_h - icon_size) / 2.0,
                icon_size,
            )
            rx_pos += icon_size + unit * 0.5

        text_y = y + (row_h - line_h) / 2.0 + fm_line.ascent()
        _draw_shadow_text(state.weather_text, line_font, rx_pos, text_y)


class UIOverlay(QWidget):
    """Unified box-free / frosted HUD overlay and Idle TV ambient corner display."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.overlay_mode = "full"  # "full", "minimal", "off"
        self.hud_style = "white_shadow"
        self.show_filename = True
        self.show_metadata = True
        self.show_counter = True
        self.show_progress_bar = True
        self.clock_mode = "none"  # "none", "current", "elapsed"
        self.clock_format = "%H:%M"
        self.is_paused = False
        self.idle_tv_state: IdleTvPanelState = HIDDEN_PANEL_STATE
        self._idle_tv_active = False
        self._ui_scale = 1.0
        self._start_time = time.time()

        self._init_ui()

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock_label)

        self.apply_hud_style(self.hud_style)
        self.apply_overlay_mode()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(28, 24, 28, 16)
        main_layout.setSpacing(6)

        # Top Bar (Index Counter left, Clock right)
        top_layout = QHBoxLayout()

        self.top_right_card = StyledHudCard(self)
        top_counter_box = QHBoxLayout(self.top_right_card)
        top_counter_box.setContentsMargins(0, 0, 0, 0)
        self.lbl_counter = QLabel("0 / 0", self.top_right_card)
        self.lbl_counter.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
        top_counter_box.addWidget(self.lbl_counter)

        self.clock_card = StyledHudCard(self)
        clock_box = QHBoxLayout(self.clock_card)
        clock_box.setContentsMargins(0, 0, 0, 0)
        self.lbl_clock = QLabel("", self.clock_card)
        clock_font = QFont("Segoe UI", 24, QFont.Weight.Light)
        self.lbl_clock.setFont(clock_font)
        clock_box.addWidget(self.lbl_clock)
        self.clock_card.hide()

        top_layout.addWidget(self.top_right_card, alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        top_layout.addStretch()
        top_layout.addWidget(self.clock_card, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        main_layout.addLayout(top_layout)

        main_layout.addStretch()

        # Centered Toast Notification Pill
        self.toast_card = ToastPill(self)
        toast_box = QHBoxLayout(self.toast_card)
        toast_box.setContentsMargins(4, 2, 4, 2)
        self.lbl_toast = QLabel("", self.toast_card)
        self.lbl_toast.setFont(QFont("Segoe UI", 14, QFont.Weight.DemiBold))
        toast_box.addWidget(self.lbl_toast)
        self.toast_card.hide()

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self.toast_card.hide)

        # Centered Paused Indicator Pill
        self.paused_card = ToastPill(self)
        paused_box = QHBoxLayout(self.paused_card)
        paused_box.setContentsMargins(4, 2, 4, 2)
        self.lbl_paused = QLabel("PAUSED", self.paused_card)
        self.lbl_paused.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.lbl_paused.setStyleSheet("color: #fbbf24;")
        paused_box.addWidget(self.lbl_paused)
        self.paused_card.hide()

        main_layout.addWidget(self.toast_card, alignment=Qt.AlignmentFlag.AlignCenter)
        main_layout.addWidget(self.paused_card, alignment=Qt.AlignmentFlag.AlignCenter)
        main_layout.addStretch()

        # Bottom Unified Stack (Filename/Folder + EXIF Metadata + Slim Progress Bar)
        bottom_layout = QVBoxLayout()
        bottom_layout.setSpacing(6)

        self.bottom_card = StyledHudCard(self)
        bottom_box = QVBoxLayout(self.bottom_card)
        bottom_box.setContentsMargins(0, 0, 0, 0)
        bottom_box.setSpacing(2)

        self.lbl_date = QLabel("", self.bottom_card)
        self.lbl_date.setFont(QFont("Segoe UI", 12, QFont.Weight.Normal))

        self.lbl_exif = QLabel("", self.bottom_card)
        self.lbl_exif.setFont(QFont("Segoe UI", 11, QFont.Weight.Normal))

        bottom_box.addWidget(self.lbl_date)
        bottom_box.addWidget(self.lbl_exif)

        self.top_left_card = StyledHudCard(self)
        file_box = QVBoxLayout(self.top_left_card)
        file_box.setContentsMargins(0, 0, 0, 0)
        file_box.setSpacing(1)

        self.lbl_folder = QLabel("", self.top_left_card)
        self.lbl_folder.setFont(QFont("Segoe UI", 11, QFont.Weight.Medium))

        self.lbl_filename = QLabel("", self.top_left_card)
        self.lbl_filename.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))

        file_box.addWidget(self.lbl_folder)
        file_box.addWidget(self.lbl_filename)

        # Progress Bar (slim #3b82f6 accent matching RPS 5)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setFixedHeight(3)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: rgba(255, 255, 255, 28);
                border: none;
                border-radius: 1px;
            }
            QProgressBar::chunk {
                background-color: #3b82f6;
                border-radius: 1px;
            }
        """)

        bottom_layout.addWidget(self.bottom_card, alignment=Qt.AlignmentFlag.AlignLeft)
        bottom_layout.addWidget(self.top_left_card, alignment=Qt.AlignmentFlag.AlignLeft)
        bottom_layout.addWidget(self.progress_bar)

        main_layout.addLayout(bottom_layout)

    def apply_hud_style(self, style: str) -> None:
        """Applies one of the 5 RPS 5 HUD styles uniformly across all HUD items."""
        norm = (style or "white_shadow").strip().lower()
        if norm not in HUD_STYLES:
            norm = "white_shadow"
        self.hud_style = norm

        if norm == "white_plain":
            frame_qss = "QFrame#hudContainer { background: transparent; border: none; padding: 0px; }"
            fg = "#ffffff"
            fg_sub = "rgba(255, 255, 255, 220)"
            shadow = False
        elif norm == "black_plain":
            frame_qss = "QFrame#hudContainer { background: transparent; border: none; padding: 0px; }"
            fg = "#000000"
            fg_sub = "rgba(0, 0, 0, 210)"
            shadow = False
        elif norm == "frosted_dark":
            frame_qss = """
                QFrame#hudContainer {
                    background-color: rgba(14, 14, 18, 184);
                    border: 1px solid rgba(255, 255, 255, 28);
                    border-radius: 8px;
                    padding: 6px 12px;
                }
            """
            fg = "#f8fafc"
            fg_sub = "rgba(248, 250, 252, 210)"
            shadow = False
        elif norm == "frosted_light":
            frame_qss = """
                QFrame#hudContainer {
                    background-color: rgba(245, 247, 250, 210);
                    border: 1px solid rgba(15, 23, 42, 30);
                    border-radius: 8px;
                    padding: 6px 12px;
                }
            """
            fg = "#0f172a"
            fg_sub = "rgba(15, 23, 42, 210)"
            shadow = False
        else:  # white_shadow (RPS 5 default)
            frame_qss = "QFrame#hudContainer { background: transparent; border: none; padding: 0px; }"
            fg = "#ffffff"
            fg_sub = "rgba(255, 255, 255, 230)"
            shadow = True

        for card in (self.top_left_card, self.top_right_card, self.bottom_card, self.clock_card):
            card.setStyleSheet(frame_qss)
            _apply_shadow(card, shadow)

        primary_qss = f"color: {fg}; background: transparent; border: none;"
        sub_qss = f"color: {fg_sub}; background: transparent; border: none;"
        self.lbl_filename.setStyleSheet(primary_qss)
        self.lbl_counter.setStyleSheet(primary_qss)
        self.lbl_clock.setStyleSheet(primary_qss)
        self.lbl_folder.setStyleSheet(sub_qss)
        self.lbl_date.setStyleSheet(primary_qss)
        self.lbl_exif.setStyleSheet(sub_qss)

    def apply_config(self, config) -> None:
        """Synchronizes HUD style, visibility toggles, and clock configuration from ConfigManager."""
        self.overlay_mode = str(config.get("overlay_mode", "full"))
        self.show_filename = bool(config.get("show_filename", True))
        self.show_metadata = bool(config.get("show_metadata", True))
        self.show_counter = bool(config.get("show_counter", True))
        self.show_progress_bar = bool(config.get("show_progress_bar", True))
        self.clock_mode = str(config.get("clock_mode", "none"))
        self.clock_format = str(config.get("clock_format", "%H:%M"))
        self._idle_tv_active = bool(config.get("idle_tv_mode", False))
        scale_pct = int(config.get("ui_scale_percent", 0) or 0)
        self._ui_scale = (scale_pct / 100.0) if scale_pct > 0 else 1.0

        self.apply_hud_style(config.get("hud_style", "white_shadow"))
        self._sync_clock_timer()
        self.apply_overlay_mode()
        self.update()

    def _sync_clock_timer(self) -> None:
        if self.clock_mode != "none" and not self._idle_tv_active:
            self._update_clock_label()
            if not self._clock_timer.isActive():
                self._clock_timer.start()
        else:
            self._clock_timer.stop()

    def _update_clock_label(self) -> None:
        if self.clock_mode == "current":
            self.lbl_clock.setText(_format_clock_string(datetime.now(), self.clock_format))
        elif self.clock_mode == "elapsed":
            elapsed = max(0, int(time.time() - self._start_time))
            hrs, rem = divmod(elapsed, 3600)
            mins, secs = divmod(rem, 60)
            if hrs > 0:
                self.lbl_clock.setText(f"{hrs}:{mins:02d}:{secs:02d}")
            else:
                self.lbl_clock.setText(f"{mins:02d}:{secs:02d}")
        else:
            self.lbl_clock.setText("")

    def update_metadata(self, meta: Dict[str, Any], current_index: int, total_count: int):
        """Updates text fields with new photo/video details (clean box-free typography)."""
        folder = meta.get("folder_name", "") or ""
        file_name = meta.get("file_name", "") or ""
        date_taken = meta.get("date_taken", "") or ""
        camera = meta.get("camera", "") or ""
        exposure = meta.get("exposure", "") or ""
        dimensions = meta.get("dimensions", "") or ""

        self.lbl_folder.setText(folder)
        self.lbl_folder.setVisible(bool(folder))
        self.lbl_filename.setText(file_name)
        self.lbl_counter.setText(f"{current_index:,} / {total_count:,}")

        date_parts = []
        if date_taken:
            date_parts.append(date_taken)
        if dimensions:
            date_parts.append(dimensions)
        date_text = "   ·   ".join(date_parts)
        self.lbl_date.setText(date_text)
        self.lbl_date.setVisible(bool(date_text))

        exif_parts = []
        if camera:
            exif_parts.append(camera)
        if exposure:
            exif_parts.append(exposure)
        exif_str = "   ·   ".join(exif_parts)
        self.lbl_exif.setText(exif_str)
        self.lbl_exif.setVisible(bool(exif_str))

    def set_idle_tv_state(self, state: IdleTvPanelState) -> None:
        """Updates the Idle TV corner panel with value-equality dirty checking."""
        if state == self.idle_tv_state:
            return
        self.idle_tv_state = state
        self._idle_tv_active = state.visible
        self.apply_overlay_mode()
        self.update()

    def render_idle_tv_pixmap(self, size: QSize) -> QPixmap:
        """Renders the Idle TV corner panel into a transparent QPixmap (used for testing & preview)."""
        w = max(1, size.width())
        h = max(1, size.height())
        pm = QPixmap(w, h)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        draw_idle_tv_panel(painter, w, h, self.idle_tv_state, self._ui_scale)
        painter.end()
        return pm

    def paintEvent(self, event):
        if self.idle_tv_state.visible:
            painter = QPainter(self)
            draw_idle_tv_panel(painter, self.width(), self.height(), self.idle_tv_state, self._ui_scale)
            painter.end()
        super().paintEvent(event)

    def set_paused(self, paused: bool):
        self.is_paused = paused
        self.paused_card.setVisible(paused)

    def show_temporary_message(self, message: str, duration_ms: int = 2500):
        """Displays a temporary HUD pill notification that auto-dismisses after duration_ms."""
        self.lbl_toast.setText(message)
        self.toast_card.show()
        self.toast_card.raise_()
        self._toast_timer.start(duration_ms)

    def toggle_filename(self) -> bool:
        self.show_filename = not self.show_filename
        self.apply_overlay_mode()
        return self.show_filename

    def toggle_metadata(self) -> bool:
        self.show_metadata = not self.show_metadata
        self.apply_overlay_mode()
        return self.show_metadata

    def cycle_clock_mode(self) -> str:
        modes = ["none", "current", "elapsed"]
        idx = (modes.index(self.clock_mode) + 1) % len(modes) if self.clock_mode in modes else 0
        self.clock_mode = modes[idx]
        self._sync_clock_timer()
        self.apply_overlay_mode()
        return self.clock_mode

    def cycle_overlay_mode(self) -> str:
        modes = ["full", "minimal", "off"]
        idx = (modes.index(self.overlay_mode) + 1) % len(modes) if self.overlay_mode in modes else 0
        self.overlay_mode = modes[idx]
        self.apply_overlay_mode()
        return self.overlay_mode

    def apply_overlay_mode(self, show_progress_bar: Optional[bool] = None):
        if show_progress_bar is not None:
            self.show_progress_bar = show_progress_bar

        show_pb = bool(self.show_progress_bar) and not self._idle_tv_active
        show_std_clock = self.clock_mode != "none" and not self._idle_tv_active

        if self.idle_tv_state.visible and self.overlay_mode == "full":
            # Ambient Idle TV stays clean unless user explicitly asks for filename/metadata toggles
            self.top_left_card.hide()
            self.top_right_card.hide()
            self.bottom_card.hide()
            self.clock_card.hide()
            self.progress_bar.hide()
            return

        if self.overlay_mode == "full":
            self.top_left_card.setVisible(self.show_filename)
            self.top_right_card.setVisible(self.show_counter)
            self.bottom_card.setVisible(self.show_metadata)
            self.clock_card.setVisible(show_std_clock)
            self.progress_bar.setVisible(show_pb)
        elif self.overlay_mode == "minimal":
            self.top_left_card.setVisible(self.show_filename)
            self.top_right_card.setVisible(self.show_counter)
            self.bottom_card.hide()
            self.clock_card.setVisible(show_std_clock)
            self.progress_bar.setVisible(show_pb)
        else:  # "off"
            self.top_left_card.hide()
            self.top_right_card.hide()
            self.bottom_card.hide()
            self.clock_card.hide()
            self.progress_bar.hide()
