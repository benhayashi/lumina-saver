"""Modern native PySide6 Settings Dialog modeled directly on RPS 5's design system."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from lumina_saver import __version__
from lumina_saver.config import ConfigManager
from lumina_saver.idle_tv import IdleTvWeatherService, WeatherFetchWorker
from lumina_saver.indexer import MediaIndexer


# ---------------------------------------------------------------------------
# RPS 5 Theme & Scale Stylesheet Generator
# ---------------------------------------------------------------------------

DARK_PALETTE = {
    "bg": "#111317",
    "surface": "#1b1e25",
    "surface_alt": "#232730",
    "border": "#2f3542",
    "text": "#f3f4f6",
    "muted": "#9ca3af",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "accent_soft": "rgba(59, 130, 246, 0.18)",
    "danger": "#ef4444",
    "success": "#22c55e",
}

LIGHT_PALETTE = {
    "bg": "#f3f5f8",
    "surface": "#ffffff",
    "surface_alt": "#eef1f6",
    "border": "#d4dae3",
    "text": "#111827",
    "muted": "#4b5563",
    "accent": "#2563eb",
    "accent_hover": "#1d4ed8",
    "accent_soft": "rgba(37, 99, 235, 0.14)",
    "danger": "#dc2626",
    "success": "#16a34a",
}


def build_stylesheet(theme: str = "dark", scale_percent: int = 0) -> str:
    """Generates the Qt stylesheet matching RPS 5's Dark/Light palette and UI scale."""
    p = LIGHT_PALETTE if (theme or "dark").lower() == "light" else DARK_PALETTE
    scale = (scale_percent / 100.0) if scale_percent and scale_percent > 0 else 1.0

    def px(n: float) -> int:
        return max(9, int(round(n * scale)))

    return f"""
        QDialog, QWidget#mainArea, QScrollArea, QWidget#pageContent {{
            background-color: {p['bg']};
            color: {p['text']};
            font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', 'Ubuntu', sans-serif;
            font-size: {px(13)}px;
        }}
        QScrollArea {{
            border: none;
        }}
        QFrame#sidebar {{
            background-color: {p['surface']};
            border-right: 1px solid {p['border']};
        }}
        QFrame#topbar {{
            background-color: {p['surface']};
            border-bottom: 1px solid {p['border']};
        }}
        QFrame#sidebarFooter {{
            background: transparent;
            border-top: 1px solid {p['border']};
            padding-top: 8px;
        }}
        QLabel#brandTitle {{
            font-size: {px(18)}px;
            font-weight: 700;
            color: {p['text']};
        }}
        QLabel#brandSub {{
            font-size: {px(11)}px;
            color: {p['muted']};
        }}
        QLabel#pageTitle {{
            font-size: {px(19)}px;
            font-weight: 600;
            color: {p['text']};
        }}
        QLabel#cardTitle {{
            font-size: {px(15)}px;
            font-weight: 600;
            color: {p['text']};
        }}
        QLabel#mutedLabel {{
            color: {p['muted']};
            font-size: {px(12)}px;
        }}
        QLabel#hintLabel {{
            color: {p['muted']};
            font-size: {px(11)}px;
        }}
        QLabel#versionBadge {{
            background-color: {p['surface_alt']};
            border: 1px solid {p['border']};
            border-radius: 10px;
            padding: 2px 8px;
            font-size: {px(11)}px;
            font-weight: 600;
            color: {p['text']};
        }}
        QLabel#accentBadge {{
            background-color: {p['accent_soft']};
            border: 1px solid {p['accent']};
            border-radius: 10px;
            padding: 3px 10px;
            font-size: {px(11)}px;
            font-weight: 600;
            color: {p['text']};
        }}
        QLabel#statusPill {{
            background-color: {p['surface_alt']};
            border: 1px solid {p['border']};
            border-radius: 12px;
            padding: 4px 10px;
            font-size: {px(11)}px;
            font-weight: 500;
            color: {p['text']};
        }}
        QLabel#saveStatusLabel {{
            font-size: {px(11)}px;
            color: {p['muted']};
        }}
        QLabel#saveStatusLabel[saved="true"] {{
            color: {p['success']};
        }}
        QFrame#settingsCard {{
            background-color: {p['surface']};
            border: 1px solid {p['border']};
            border-radius: 10px;
        }}
        QFrame#folderChip {{
            background-color: {p['surface_alt']};
            border: 1px solid {p['border']};
            border-radius: 7px;
        }}
        QPushButton[navTab="true"] {{
            text-align: left;
            padding: {px(8)}px {px(12)}px;
            border: none;
            border-radius: 8px;
            background: transparent;
            color: {p['text']};
            font-size: {px(13)}px;
            font-weight: 500;
        }}
        QPushButton[navTab="true"]:hover {{
            background-color: {p['surface_alt']};
        }}
        QPushButton[navTab="true"]:checked {{
            background-color: {p['accent']};
            color: #ffffff;
            font-weight: 600;
        }}
        QPushButton#primaryBtn {{
            background-color: {p['accent']};
            color: #ffffff;
            border: 1px solid transparent;
            border-radius: 7px;
            padding: {px(7)}px {px(14)}px;
            font-weight: 600;
        }}
        QPushButton#primaryBtn:hover {{
            background-color: {p['accent_hover']};
        }}
        QPushButton#secondaryBtn {{
            background-color: {p['surface_alt']};
            color: {p['text']};
            border: 1px solid {p['border']};
            border-radius: 7px;
            padding: {px(7)}px {px(14)}px;
            font-weight: 600;
        }}
        QPushButton#secondaryBtn:hover {{
            border-color: {p['accent']};
        }}
        QPushButton#dangerBtn {{
            background: transparent;
            color: {p['danger']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            padding: {px(3)}px {px(9)}px;
            font-size: {px(11)}px;
            font-weight: 600;
        }}
        QPushButton#dangerBtn:hover {{
            border-color: {p['danger']};
        }}
        QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
            background-color: {p['surface_alt']};
            color: {p['text']};
            border: 1px solid {p['border']};
            border-radius: 7px;
            padding: {px(6)}px {px(9)}px;
            font-size: {px(13)}px;
        }}
        QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
            border-color: {p['accent']};
        }}
        QComboBox QAbstractItemView {{
            background-color: {p['surface']};
            color: {p['text']};
            border: 1px solid {p['border']};
            selection-background-color: {p['accent']};
            selection-color: #ffffff;
        }}
        QCheckBox {{
            spacing: 8px;
            color: {p['text']};
            font-size: {px(13)}px;
            background: transparent;
        }}
        QSlider::groove:horizontal {{
            height: 6px;
            background: {p['surface_alt']};
            border: 1px solid {p['border']};
            border-radius: 3px;
        }}
        QSlider::sub-page:horizontal {{
            background: {p['accent']};
            border-radius: 3px;
        }}
        QSlider::handle:horizontal {{
            width: 16px;
            height: 16px;
            margin: -6px 0;
            border-radius: 8px;
            background: #ffffff;
            border: 2px solid {p['accent']};
        }}
        QTableWidget {{
            background-color: {p['surface']};
            color: {p['text']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            gridline-color: {p['border']};
        }}
        QHeaderView::section {{
            background-color: {p['surface_alt']};
            color: {p['text']};
            border: none;
            border-bottom: 1px solid {p['border']};
            padding: 6px 10px;
            font-weight: 600;
        }}
        QLabel {{
            background: transparent;
            color: {p['text']};
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 10px;
            margin: 2px;
        }}
        QScrollBar::handle:vertical {{
            background: {p['border']};
            border-radius: 4px;
            min-height: 24px;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}
    """


class SettingsCard(QFrame):
    """Card widget matching RPS 5's `.card` container with searchable text index."""

    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("settingsCard")
        self.card_title = title
        self.search_text = f"{title} {subtitle}".lower()

        self.body_layout = QVBoxLayout(self)
        self.body_layout.setContentsMargins(20, 16, 20, 16)
        self.body_layout.setSpacing(10)

        self.header_row = QHBoxLayout()
        header_text = QVBoxLayout()
        header_text.setSpacing(2)

        lbl_title = QLabel(title, self)
        lbl_title.setObjectName("cardTitle")
        header_text.addWidget(lbl_title)

        if subtitle:
            lbl_sub = QLabel(subtitle, self)
            lbl_sub.setObjectName("mutedLabel")
            lbl_sub.setWordWrap(True)
            header_text.addWidget(lbl_sub)

        self.header_row.addLayout(header_text, 1)
        self.body_layout.addLayout(self.header_row)

    def register_keywords(self, *terms: str) -> None:
        extra = " ".join(t.lower() for t in terms if t)
        self.search_text = f"{self.search_text} {extra}"


class SettingsDialog(QDialog):
    """Sidebar-navigated, card-based Settings Dialog with Dark/Light themes and live search."""

    def __init__(
        self,
        config: ConfigManager,
        indexer: Optional[MediaIndexer] = None,
        parent=None,
        launched_from_player: bool = False,
    ):
        super().__init__(parent)
        self.config = config
        self.indexer = indexer
        self.launched_from_player = launched_from_player
        self._loading = True
        self._dirty = False
        self._weather_worker: Optional[WeatherFetchWorker] = None
        self._bg_color = str(self.config.get("background_color", "#000000") or "#000000")
        self._folders: List[str] = list(self.config.media_directories)

        self.nav_buttons: List[QPushButton] = []
        self.tab_titles: List[str] = []
        self.all_cards: List[Tuple[int, SettingsCard]] = []
        self._current_tab = 0

        self.setWindowTitle("LuminaSaver — Settings")
        self._apply_initial_size()

        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(300)
        self._autosave_timer.timeout.connect(self._flush_autosave)

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(1500)
        self._status_timer.timeout.connect(self._refresh_index_status)

        self._build_shell()
        self._build_tabs()
        self._load_values()
        self._apply_theme_and_scale()
        self._refresh_index_status()
        self._refresh_filter_match_badge()
        self._wire_signals()

        self._loading = False
        if self.indexer is not None:
            self._status_timer.start()

    # ------------------------------------------------------------------
    # Window sizing & shell
    # ------------------------------------------------------------------

    def _apply_initial_size(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = min(1160, int(avail.width() * 0.88))
            h = min(780, int(avail.height() * 0.88))
            self.resize(max(860, w), max(560, h))
        else:
            self.resize(1100, 740)

    def _build_shell(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Left Sidebar ----
        self.sidebar = QFrame(self)
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(252)
        sb = QVBoxLayout(self.sidebar)
        sb.setContentsMargins(14, 18, 14, 14)
        sb.setSpacing(10)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        lbl_brand = QLabel("LuminaSaver", self.sidebar)
        lbl_brand.setObjectName("brandTitle")
        lbl_ver = QLabel(__version__, self.sidebar)
        lbl_ver.setObjectName("versionBadge")
        brand_row.addWidget(lbl_brand)
        brand_row.addWidget(lbl_ver)
        brand_row.addStretch()
        sb.addLayout(brand_row)

        lbl_sub = QLabel("Modern Media Screensaver", self.sidebar)
        lbl_sub.setObjectName("brandSub")
        sb.addWidget(lbl_sub)

        self.search_input = QLineEdit(self.sidebar)
        self.search_input.setPlaceholderText("Search settings...")
        self.search_input.setClearButtonEnabled(True)
        sb.addWidget(self.search_input)

        self.nav_layout = QVBoxLayout()
        self.nav_layout.setSpacing(3)
        sb.addLayout(self.nav_layout)
        sb.addStretch(1)

        # Sidebar Footer
        footer = QFrame(self.sidebar)
        footer.setObjectName("sidebarFooter")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(0, 10, 0, 0)
        fl.setSpacing(8)

        self.lbl_index_status = QLabel("Media index ready", footer)
        self.lbl_index_status.setObjectName("statusPill")
        self.lbl_index_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        fl.addWidget(self.lbl_index_status)

        self.lbl_save_status = QLabel("Auto-save active", footer)
        self.lbl_save_status.setObjectName("saveStatusLabel")
        self.lbl_save_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        fl.addWidget(self.lbl_save_status)

        launch_label = "Apply & Resume" if self.launched_from_player else "Launch Slideshow"
        self.btn_launch = QPushButton(launch_label, footer)
        self.btn_launch.setObjectName("primaryBtn")
        self.btn_launch.clicked.connect(self._on_launch)
        fl.addWidget(self.btn_launch)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.btn_save = QPushButton("Save", footer)
        self.btn_save.setObjectName("secondaryBtn")
        self.btn_save.clicked.connect(self._on_save_clicked)

        self.btn_close = QPushButton("Close", footer)
        self.btn_close.setObjectName("secondaryBtn")
        self.btn_close.clicked.connect(self.reject)

        action_row.addWidget(self.btn_save)
        action_row.addWidget(self.btn_close)
        fl.addLayout(action_row)

        sb.addWidget(footer)
        root.addWidget(self.sidebar)

        # ---- Main Area ----
        main_area = QWidget(self)
        main_area.setObjectName("mainArea")
        ma = QVBoxLayout(main_area)
        ma.setContentsMargins(0, 0, 0, 0)
        ma.setSpacing(0)

        topbar = QFrame(main_area)
        topbar.setObjectName("topbar")
        tb = QHBoxLayout(topbar)
        tb.setContentsMargins(24, 14, 24, 14)
        tb.setSpacing(14)

        self.lbl_page_title = QLabel("Folders", topbar)
        self.lbl_page_title.setObjectName("pageTitle")
        tb.addWidget(self.lbl_page_title)
        tb.addStretch()

        tb.addWidget(QLabel("UI Scale", topbar))
        self.combo_ui_scale = QComboBox(topbar)
        self.combo_ui_scale.addItem("Auto (OS DPI)", 0)
        self.combo_ui_scale.addItem("100%", 100)
        self.combo_ui_scale.addItem("125%", 125)
        self.combo_ui_scale.addItem("150% (4K TV)", 150)
        self.combo_ui_scale.addItem("175%", 175)
        self.combo_ui_scale.addItem("200% (4K TV Large)", 200)
        tb.addWidget(self.combo_ui_scale)

        tb.addWidget(QLabel("Theme", topbar))
        self.combo_theme = QComboBox(topbar)
        self.combo_theme.addItem("Dark", "dark")
        self.combo_theme.addItem("Light", "light")
        tb.addWidget(self.combo_theme)

        ma.addWidget(topbar)

        self.stack = QStackedWidget(main_area)
        ma.addWidget(self.stack, 1)

        # Dedicated search results scroll page (index added after tabs)
        self._search_scroll = QScrollArea(self.stack)
        self._search_scroll.setWidgetResizable(True)
        self._search_container = QWidget(self._search_scroll)
        self._search_container.setObjectName("pageContent")
        self._search_layout = QVBoxLayout(self._search_container)
        self._search_layout.setContentsMargins(24, 18, 24, 24)
        self._search_layout.setSpacing(14)
        self._search_lbl_empty = QLabel("No matching settings found.", self._search_container)
        self._search_lbl_empty.setObjectName("mutedLabel")
        self._search_layout.addWidget(self._search_lbl_empty)
        self._search_layout.addStretch(1)
        self._search_scroll.setWidget(self._search_container)

        root.addWidget(main_area, 1)

    def _add_tab(self, title: str, cards: List[SettingsCard]) -> int:
        idx = len(self.tab_titles)
        self.tab_titles.append(title)

        btn = QPushButton(title, self.sidebar)
        btn.setProperty("navTab", True)
        btn.setCheckable(True)
        btn.setAutoExclusive(True)
        btn.clicked.connect(lambda _=False, i=idx: self.select_tab(i))
        self.nav_layout.addWidget(btn)
        self.nav_buttons.append(btn)

        scroll = QScrollArea(self.stack)
        scroll.setWidgetResizable(True)
        container = QWidget(scroll)
        container.setObjectName("pageContent")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 18, 24, 24)
        layout.setSpacing(14)

        for card in cards:
            layout.addWidget(card)
            self.all_cards.append((idx, card))

        layout.addStretch(1)
        scroll.setWidget(container)
        self.stack.addWidget(scroll)
        return idx

    def select_tab(self, index: int) -> None:
        if self.search_input.text().strip():
            self.search_input.clear()
        if 0 <= index < len(self.tab_titles):
            self._current_tab = index
            self.stack.setCurrentIndex(index)
            self.lbl_page_title.setText(self.tab_titles[index])
            self.nav_buttons[index].setChecked(True)

    # ------------------------------------------------------------------
    # Build All 8 Tabs
    # ------------------------------------------------------------------

    def _build_tabs(self) -> None:
        self._add_tab("Folders", self._build_folders_tab())
        self._add_tab("Slideshow & Transitions", self._build_slideshow_tab())
        self._add_tab("Idle TV Mode", self._build_idle_tv_tab())
        self._add_tab("Orientation & Filters", self._build_filters_tab())
        self._add_tab("Media & Codecs", self._build_media_tab())
        self._add_tab("Display, Power & HUD", self._build_display_hud_tab())
        self._add_tab("Keyboard & Mouse", self._build_input_tab())
        self._add_tab("Shortcuts & About", self._build_shortcuts_tab())

        self._search_page_index = self.stack.addWidget(self._search_scroll)
        self.select_tab(0)

    def _make_field(self, label_text: str, widget: QWidget, hint: str = "") -> QWidget:
        box = QWidget(self)
        vl = QVBoxLayout(box)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(4)
        lbl = QLabel(label_text, box)
        vl.addWidget(lbl)
        vl.addWidget(widget)
        if hint:
            h = QLabel(hint, box)
            h.setObjectName("hintLabel")
            h.setWordWrap(True)
            vl.addWidget(h)
        return box

    def _build_folders_tab(self) -> List[SettingsCard]:
        # Card 1: Media Folders
        c_folders = SettingsCard(
            "Media Folders",
            "Select local folders or network shares containing your photos and videos.",
        )
        btn_add = QPushButton("+ Add Folder...", c_folders)
        btn_add.setObjectName("primaryBtn")
        btn_add.clicked.connect(self._add_folder)
        c_folders.header_row.addWidget(btn_add, 0, Qt.AlignmentFlag.AlignTop)

        self.chips_container = QWidget(c_folders)
        self.chips_layout = QVBoxLayout(self.chips_container)
        self.chips_layout.setContentsMargins(0, 0, 0, 0)
        self.chips_layout.setSpacing(6)
        c_folders.body_layout.addWidget(self.chips_container)
        c_folders.register_keywords("directories", "network", "smb", "path", "library")

        # Card 2: Excluded Subfolders & Scanning
        c_scan = SettingsCard("Scanning Options")
        c_scan.body_layout.addWidget(QLabel("Excluded Subfolder Names (one per line)", c_scan))
        self.txt_excluded = QPlainTextEdit(c_scan)
        self.txt_excluded.setPlaceholderText("e.g. thumbnails\narchive")
        self.txt_excluded.setFixedHeight(78)
        c_scan.body_layout.addWidget(self.txt_excluded)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.chk_subfolders = QCheckBox("Include subfolders", c_scan)
        self.chk_ignore_hidden_files = QCheckBox("Ignore hidden files (dotfiles)", c_scan)
        self.chk_ignore_hidden_folders = QCheckBox("Ignore hidden folders", c_scan)
        grid.addWidget(self.chk_subfolders, 0, 0)
        grid.addWidget(self.chk_ignore_hidden_files, 0, 1)
        grid.addWidget(self.chk_ignore_hidden_folders, 1, 0)
        c_scan.body_layout.addLayout(grid)

        row = QHBoxLayout()
        self.spin_reindex = QSpinBox(c_scan)
        self.spin_reindex.setRange(0, 1440)
        self.spin_reindex.setSuffix(" min (0 = off)")
        row.addWidget(self._make_field("Auto Re-Index Interval", self.spin_reindex))

        self.btn_reindex = QPushButton("Force Re-Index Now", c_scan)
        self.btn_reindex.setObjectName("secondaryBtn")
        self.btn_reindex.clicked.connect(self._force_reindex)
        row.addWidget(self.btn_reindex, 0, Qt.AlignmentFlag.AlignBottom)
        c_scan.body_layout.addLayout(row)
        c_scan.register_keywords("hidden", "exclude", "scan", "reindex", "subfolders")

        return [c_folders, c_scan]

    def _build_slideshow_tab(self) -> List[SettingsCard]:
        c_timing = SettingsCard("Timing & Ordering")
        g = QGridLayout()
        g.setSpacing(12)

        self.spin_dur = QDoubleSpinBox(c_timing)
        self.spin_dur.setRange(1.0, 3600.0)
        self.spin_dur.setSingleStep(1.0)
        g.addWidget(self._make_field("Minimum Display Duration (seconds)", self.spin_dur), 0, 0)

        self.spin_dur_max = QDoubleSpinBox(c_timing)
        self.spin_dur_max.setRange(1.0, 3600.0)
        self.spin_dur_max.setSingleStep(1.0)
        g.addWidget(self._make_field("Maximum Display Duration (seconds)", self.spin_dur_max), 0, 1)

        self.combo_sort = QComboBox(c_timing)
        self.combo_sort.addItem("Path & Filename", "path")
        self.combo_sort.addItem("Modified Date (newest first)", "modified")
        self.combo_sort.addItem("File Size (largest first)", "size")
        self.combo_sort.addItem("Index ID (legacy order)", "id")
        g.addWidget(self._make_field("Sequential Sort By (when Shuffle is off)", self.combo_sort), 1, 0, 1, 2)
        c_timing.body_layout.addLayout(g)

        trow = QHBoxLayout()
        self.chk_shuffle = QCheckBox("Shuffle Photos (Random order)", c_timing)
        self.chk_variable_dur = QCheckBox("Vary duration between min and max", c_timing)
        trow.addWidget(self.chk_shuffle)
        trow.addWidget(self.chk_variable_dur)
        trow.addStretch()
        c_timing.body_layout.addLayout(trow)
        c_timing.register_keywords("duration", "random", "sequential", "shuffle", "order", "sort")

        c_trans = SettingsCard("Transitions & Background")
        tg = QGridLayout()
        tg.setSpacing(12)

        self.combo_trans = QComboBox(c_trans)
        self.combo_trans.addItem("Fade to Black (Default, Clean)", "fade_to_black")
        self.combo_trans.addItem("Crossfade", "crossfade")
        self.combo_trans.addItem("Ken Burns", "kenburns")
        self.combo_trans.addItem("Instant Cut (No transition)", "none")
        tg.addWidget(self._make_field("Transition Style", self.combo_trans), 0, 0)

        fade_box = QWidget(c_trans)
        fv = QVBoxLayout(fade_box)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(4)
        self.lbl_fade_ms = QLabel("Fade Duration — 1200 ms", fade_box)
        self.slider_fade_ms = QSlider(Qt.Orientation.Horizontal, fade_box)
        self.slider_fade_ms.setRange(200, 4000)
        self.slider_fade_ms.setSingleStep(100)
        self.slider_fade_ms.setPageStep(200)
        self.slider_fade_ms.valueChanged.connect(
            lambda v: self.lbl_fade_ms.setText(f"Fade Duration — {v} ms")
        )
        fv.addWidget(self.lbl_fade_ms)
        fv.addWidget(self.slider_fade_ms)
        hint_fade = QLabel("Total dip-to-black or crossfade duration.", fade_box)
        hint_fade.setObjectName("hintLabel")
        fv.addWidget(hint_fade)
        tg.addWidget(fade_box, 0, 1)

        self.btn_bg_color = QPushButton("#000000", c_trans)
        self.btn_bg_color.setObjectName("secondaryBtn")
        self.btn_bg_color.clicked.connect(self._pick_bg_color)
        tg.addWidget(self._make_field("Background Color", self.btn_bg_color), 1, 0)

        c_trans.body_layout.addLayout(tg)
        self.chk_trans_manual = QCheckBox("Use transition when navigating manually", c_trans)
        c_trans.body_layout.addWidget(self.chk_trans_manual)
        c_trans.register_keywords("fade", "black", "crossfade", "ken burns", "background", "color")

        return [c_timing, c_trans]

    def _build_idle_tv_tab(self) -> List[SettingsCard]:
        c_master = SettingsCard(
            "Idle TV Mode",
            "An ambient smart-TV style display: one photo at a time on a long interval, with time, date, and local weather in the corner. Off by default.",
        )
        self.chk_idle_tv = QCheckBox("Enable Idle TV Mode", c_master)
        c_master.body_layout.addWidget(self.chk_idle_tv)
        c_master.register_keywords("ambient", "kiosk", "google tv", "immich")

        c_pres = SettingsCard("Photo Presentation")
        pg = QGridLayout()
        pg.setSpacing(12)

        self.spin_idle_interval = QSpinBox(c_pres)
        self.spin_idle_interval.setRange(10, 86400)
        pg.addWidget(
            self._make_field("Time per photo (seconds)", self.spin_idle_interval, "120 = a new photo every 2 minutes."),
            0,
            0,
        )

        self.combo_idle_fill = QComboBox(c_pres)
        self.combo_idle_fill.addItem("Smart (fill when little is cropped, else blurred backdrop)", "smart")
        self.combo_idle_fill.addItem("Whole photo over a blurred copy of itself", "blur")
        self.combo_idle_fill.addItem("Always fill screen (crops edges, keeps top)", "cover")
        self.combo_idle_fill.addItem("Whole photo with black bars", "contain")
        pg.addWidget(self._make_field("Screen Fill", self.combo_idle_fill), 0, 1)

        self.spin_idle_fade = QSpinBox(c_pres)
        self.spin_idle_fade.setRange(200, 4000)
        self.spin_idle_fade.setSingleStep(100)
        pg.addWidget(self._make_field("Fade between photos (ms)", self.spin_idle_fade), 1, 0)
        c_pres.body_layout.addLayout(pg)

        self.chk_idle_videos = QCheckBox("Include videos (default: photos only)", c_pres)
        c_pres.body_layout.addWidget(self.chk_idle_videos)
        c_pres.register_keywords("blur", "backdrop", "fill", "smart", "crop", "videos")

        c_clock = SettingsCard("Clock & Date")
        cg = QGridLayout()
        cg.setSpacing(12)

        self.combo_idle_clock_fmt = QComboBox(c_clock)
        self.combo_idle_clock_fmt.addItem("Automatic (system locale)", "auto")
        self.combo_idle_clock_fmt.addItem("12-hour", "12")
        self.combo_idle_clock_fmt.addItem("24-hour", "24")
        cg.addWidget(self._make_field("Time Format", self.combo_idle_clock_fmt), 0, 0)

        self.combo_idle_corner = QComboBox(c_clock)
        self.combo_idle_corner.addItem("Bottom right", "bottom_right")
        self.combo_idle_corner.addItem("Bottom left", "bottom_left")
        cg.addWidget(self._make_field("Corner", self.combo_idle_corner), 0, 1)
        c_clock.body_layout.addLayout(cg)

        ct = QHBoxLayout()
        self.chk_idle_show_clock = QCheckBox("Show time", c_clock)
        self.chk_idle_show_date = QCheckBox("Show date", c_clock)
        self.chk_idle_scrim = QCheckBox("Soft dark gradient behind text", c_clock)
        ct.addWidget(self.chk_idle_show_clock)
        ct.addWidget(self.chk_idle_show_date)
        ct.addWidget(self.chk_idle_scrim)
        ct.addStretch()
        c_clock.body_layout.addLayout(ct)
        c_clock.register_keywords("time", "date", "corner", "scrim", "burn-in", "oled")

        c_weather = SettingsCard(
            "Local Weather",
            'Uses keyless Open-Meteo. Leave location empty for cached IP geolocation (ipwho.is), or enter a city / "lat, lon". Nothing is contacted while Idle TV Mode is off.',
        )
        self.chk_idle_weather = QCheckBox("Show weather", c_weather)
        c_weather.body_layout.addWidget(self.chk_idle_weather)

        wg = QGridLayout()
        wg.setSpacing(12)
        self.edit_idle_location = QLineEdit(c_weather)
        self.edit_idle_location.setPlaceholderText("e.g. Boston, or 42.36, -71.06 (empty = auto)")
        wg.addWidget(self._make_field('Location (city, or "lat, lon")', self.edit_idle_location), 0, 0)

        self.combo_idle_temp_unit = QComboBox(c_weather)
        self.combo_idle_temp_unit.addItem("Automatic (system locale)", "auto")
        self.combo_idle_temp_unit.addItem("Fahrenheit (°F)", "f")
        self.combo_idle_temp_unit.addItem("Celsius (°C)", "c")
        wg.addWidget(self._make_field("Temperature Unit", self.combo_idle_temp_unit), 0, 1)
        c_weather.body_layout.addLayout(wg)

        wrow = QHBoxLayout()
        self.btn_test_weather = QPushButton("Test weather & location", c_weather)
        self.btn_test_weather.setObjectName("secondaryBtn")
        self.btn_test_weather.clicked.connect(self._on_test_weather)
        self.lbl_weather_status = QLabel("", c_weather)
        self.lbl_weather_status.setObjectName("mutedLabel")
        self.lbl_weather_status.setWordWrap(True)
        wrow.addWidget(self.btn_test_weather)
        wrow.addWidget(self.lbl_weather_status, 1)
        c_weather.body_layout.addLayout(wrow)
        c_weather.register_keywords("weather", "open-meteo", "temperature", "location", "forecast")

        return [c_master, c_pres, c_clock, c_weather]

    def _build_filters_tab(self) -> List[SettingsCard]:
        c_orient = SettingsCard(
            "Orientation & Aspect Filter",
            "Exclude portrait photos on landscape displays or match your monitor orientation using EXIF-corrected dimensions.",
        )
        self.lbl_filter_match = QLabel("Matching: —", c_orient)
        self.lbl_filter_match.setObjectName("accentBadge")
        c_orient.header_row.addWidget(self.lbl_filter_match, 0, Qt.AlignmentFlag.AlignTop)

        fg = QGridLayout()
        fg.setSpacing(12)
        self.combo_orient = QComboBox(c_orient)
        self.combo_orient.addItem("All Orientations (Landscape & Portrait)", "all")
        self.combo_orient.addItem("Landscape Only (Width > Height)", "landscape")
        self.combo_orient.addItem("Portrait Only (Height > Width)", "portrait")
        self.combo_orient.addItem("Square Only (Width = Height)", "square")
        self.combo_orient.addItem("Match Monitor Orientation", "match_monitor")
        self.combo_orient.addItem("Custom Aspect Ratio Range", "custom_ratio")
        fg.addWidget(self._make_field("Show Orientations", self.combo_orient), 0, 0, 1, 2)

        self.spin_min_ar = QDoubleSpinBox(c_orient)
        self.spin_min_ar.setRange(0.0, 20.0)
        self.spin_min_ar.setSingleStep(0.05)
        self.spin_min_ar.setDecimals(2)
        self.field_min_ar = self._make_field("Min Aspect Ratio (W/H)", self.spin_min_ar, "0 = no lower limit (e.g. 1.33)")
        fg.addWidget(self.field_min_ar, 1, 0)

        self.spin_max_ar = QDoubleSpinBox(c_orient)
        self.spin_max_ar.setRange(0.0, 20.0)
        self.spin_max_ar.setSingleStep(0.05)
        self.spin_max_ar.setDecimals(2)
        self.field_max_ar = self._make_field("Max Aspect Ratio (W/H)", self.spin_max_ar, "0 = no upper limit (e.g. 2.40)")
        fg.addWidget(self.field_max_ar, 1, 1)

        self.combo_res = QComboBox(c_orient)
        self.combo_res.addItem("None (Display all photos)", "none")
        self.combo_res.addItem("HD Minimum (1280×720+)", "720p")
        self.combo_res.addItem("Full HD Minimum (1920×1080+)", "1080p")
        self.combo_res.addItem("4K Minimum (3840×2160+)", "4k")
        fg.addWidget(self._make_field("Minimum Photo Resolution", self.combo_res), 2, 0, 1, 2)

        c_orient.body_layout.addLayout(fg)
        c_orient.register_keywords("landscape", "portrait", "square", "aspect", "ratio", "resolution", "4k", "1080p", "720p")
        return [c_orient]

    def _build_media_tab(self) -> List[SettingsCard]:
        c_photos = SettingsCard("Photos & Modern Formats")
        pg = QGridLayout()
        pg.setSpacing(12)

        self.combo_fit = QComboBox(c_photos)
        self.combo_fit.addItem("Contain (Show full image, background bars if needed)", "contain")
        self.combo_fit.addItem("Cover (Fill screen, crop edges with top bias)", "cover")
        self.combo_fit.addItem("Blurred Backdrop (Full image over blurred copy)", "blur")
        pg.addWidget(self._make_field("Image Scaling Mode", self.combo_fit), 0, 0)
        c_photos.body_layout.addLayout(pg)

        self.chk_stretch = QCheckBox("Stretch small images to fill screen", c_photos)
        c_photos.body_layout.addWidget(self.chk_stretch)

        self.edit_img_exts = QLineEdit(c_photos)
        c_photos.body_layout.addWidget(
            self._make_field("Supported Image Extensions (comma-separated)", self.edit_img_exts)
        )
        c_photos.register_keywords("heic", "jxl", "avif", "raw", "scale", "contain", "cover", "blur")

        c_vid = SettingsCard("Videos (libmpv / QtMultimedia / PyAV)")
        vg = QGridLayout()
        vg.setSpacing(12)

        self.combo_vmode = QComboBox(c_vid)
        self.combo_vmode.addItem("Play Full Video Clip", "full")
        self.combo_vmode.addItem("Match Photo Display Duration", "photo_duration")
        self.combo_vmode.addItem("Custom Time Limit", "custom")
        vg.addWidget(self._make_field("Video Playback Duration", self.combo_vmode), 0, 0)

        self.spin_max_vid = QDoubleSpinBox(c_vid)
        self.spin_max_vid.setRange(5.0, 3600.0)
        self.spin_max_vid.setSingleStep(10.0)
        vg.addWidget(self._make_field("Max Video Duration (seconds)", self.spin_max_vid), 0, 1)
        c_vid.body_layout.addLayout(vg)

        vt = QHBoxLayout()
        self.chk_mute = QCheckBox("Mute video audio", c_vid)
        self.chk_hwaccel = QCheckBox("Enable hardware acceleration", c_vid)
        vt.addWidget(self.chk_mute)
        vt.addWidget(self.chk_hwaccel)
        vt.addStretch()
        c_vid.body_layout.addLayout(vt)

        self.edit_vid_exts = QLineEdit(c_vid)
        c_vid.body_layout.addWidget(
            self._make_field("Supported Video Extensions (comma-separated)", self.edit_vid_exts)
        )
        c_vid.register_keywords("mp4", "mkv", "mov", "mute", "audio", "hardware", "codec", "mpv")

        return [c_photos, c_vid]

    def _build_display_hud_tab(self) -> List[SettingsCard]:
        c_disp = SettingsCard("Display & Multi-Monitor")
        dg = QGridLayout()
        dg.setSpacing(12)

        self.combo_wmode = QComboBox(c_disp)
        self.combo_wmode.addItem("Fullscreen (Screensaver)", "fullscreen")
        self.combo_wmode.addItem("Windowed (Resizable Window)", "windowed")
        dg.addWidget(self._make_field("Window Mode", self.combo_wmode), 0, 0)

        self.combo_mmon = QComboBox(c_disp)
        self.combo_mmon.addItem("Multi-Monitor Independent (Unique photo per screen)", "dual_independent")
        self.combo_mmon.addItem("Primary Monitor Only", "primary_only")
        dg.addWidget(self._make_field("Multi-Monitor Setup", self.combo_mmon), 0, 1)
        c_disp.body_layout.addLayout(dg)

        self.chk_interlock = QCheckBox(
            "Interlock Multi-Monitor Key Controls (Right Arrow = Screen 1, Up Arrow = Screen 2)",
            c_disp,
        )
        c_disp.body_layout.addWidget(self.chk_interlock)
        c_disp.register_keywords("monitor", "dual", "fullscreen", "windowed", "interlock")

        c_power = SettingsCard("Power Management")
        self.chk_prevent_sleep = QCheckBox(
            "Prevent Display Sleep / Screen Timeout (Keep screen awake)",
            c_power,
        )
        self.chk_prevent_sleep.setToolTip(
            "Disables screen blanking, DPMS monitor power-off, and OS screen lock timeouts while LuminaSaver is running."
        )
        c_power.body_layout.addWidget(self.chk_prevent_sleep)
        c_power.register_keywords("sleep", "timeout", "dpms", "awake", "screen saver", "power", "gnome")

        c_hud = SettingsCard("HUD Overlay")
        hg = QGridLayout()
        hg.setSpacing(12)

        self.combo_overlay = QComboBox(c_hud)
        self.combo_overlay.addItem("Full", "full")
        self.combo_overlay.addItem("Minimal", "minimal")
        self.combo_overlay.addItem("Off", "off")
        hg.addWidget(self._make_field("Overlay Mode (Toggle: O)", self.combo_overlay), 0, 0)

        self.combo_hud_style = QComboBox(c_hud)
        self.combo_hud_style.addItem("White text + soft shadow, no background (Default)", "white_shadow")
        self.combo_hud_style.addItem("White text, no background", "white_plain")
        self.combo_hud_style.addItem("Black text, no background", "black_plain")
        self.combo_hud_style.addItem("White text on frosted dark pill", "frosted_dark")
        self.combo_hud_style.addItem("Black text on frosted light pill", "frosted_light")
        hg.addWidget(self._make_field("HUD Text Style", self.combo_hud_style), 0, 1)

        self.combo_clock_mode = QComboBox(c_hud)
        self.combo_clock_mode.addItem("Hidden", "none")
        self.combo_clock_mode.addItem("Current Time", "current")
        self.combo_clock_mode.addItem("Elapsed Time", "elapsed")
        hg.addWidget(self._make_field("Clock Overlay (Cycle: T)", self.combo_clock_mode), 1, 0)

        self.edit_clock_fmt = QLineEdit(c_hud)
        self.edit_clock_fmt.setPlaceholderText("%H:%M or HH:mm")
        hg.addWidget(self._make_field("Clock Format", self.edit_clock_fmt), 1, 1)
        c_hud.body_layout.addLayout(hg)

        ht = QGridLayout()
        ht.setSpacing(8)
        self.chk_show_filename = QCheckBox("Show filename overlay (Toggle: F)", c_hud)
        self.chk_show_metadata = QCheckBox("Show EXIF metadata overlay (Toggle: M)", c_hud)
        self.chk_show_counter = QCheckBox("Show media counter", c_hud)
        self.chk_progress = QCheckBox("Show slide timer progress bar", c_hud)
        ht.addWidget(self.chk_show_filename, 0, 0)
        ht.addWidget(self.chk_show_metadata, 0, 1)
        ht.addWidget(self.chk_show_counter, 1, 0)
        ht.addWidget(self.chk_progress, 1, 1)
        c_hud.body_layout.addLayout(ht)
        c_hud.register_keywords("overlay", "hud", "frosted", "shadow", "clock", "exif", "filename", "progress")

        return [c_disp, c_power, c_hud]

    def _build_input_tab(self) -> List[SettingsCard]:
        c_in = SettingsCard("Exit & Mouse Controls")
        self.combo_mouse_sens = QComboBox(c_in)
        self.combo_mouse_sens.addItem("Sensitive (5px threshold)", "high")
        self.combo_mouse_sens.addItem("Normal (15px threshold)", "medium")
        self.combo_mouse_sens.addItem("Insensitive (50px threshold)", "low")
        self.combo_mouse_sens.addItem("Ignore mouse movement", "none")
        c_in.body_layout.addWidget(self._make_field("Screensaver Mouse Sensitivity", self.combo_mouse_sens))

        self.chk_only_esc = QCheckBox("Only Escape key exits (disables Q to quit)", c_in)
        self.chk_browse_mouse = QCheckBox("Use mouse buttons to browse in windowed/fullscreen mode (Left: Next, Right: Prev)", c_in)
        c_in.body_layout.addWidget(self.chk_only_esc)
        c_in.body_layout.addWidget(self.chk_browse_mouse)
        c_in.register_keywords("mouse", "escape", "quit", "exit", "click", "sensitivity")
        return [c_in]

    def _build_shortcuts_tab(self) -> List[SettingsCard]:
        c_keys = SettingsCard("Keyboard Shortcuts")
        shortcuts = [
            ("Esc", "Exit slideshow / screensaver (or close Settings)"),
            ("Q", "Exit slideshow (unless 'Only Escape key exits' is enabled)"),
            ("S", "Open / apply Settings dialog live during slideshow"),
            ("Space", "Pause / Resume slideshow (all displays)"),
            ("Right / N", "Next media (Screen 1 when multi-monitor interlocked)"),
            ("Left / P", "Previous media (Screen 1 when multi-monitor interlocked)"),
            ("Up / PgUp", "Skip folder (single) / Screen 2 Next (dual interlocked)"),
            ("Down / PgDn", "Jump 10 forward (single) / Screen 2 Previous (dual interlocked)"),
            ("Tab", "Switch active focus between monitors"),
            ("F", "Toggle filename overlay"),
            ("M", "Toggle EXIF metadata overlay"),
            ("T", "Cycle clock overlay (Hidden / Current / Elapsed)"),
            ("O", "Cycle HUD mode (Full / Minimal / Off)"),
            ("R", "Toggle Random / Sequential playback order"),
            ("E", "Open current file location in file manager"),
        ]
        table = QTableWidget(len(shortcuts), 2, c_keys)
        table.setHorizontalHeaderLabels(["Key", "Action"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.setMinimumHeight(len(shortcuts) * 28 + 38)
        for r, (k, desc) in enumerate(shortcuts):
            table.setItem(r, 0, QTableWidgetItem(k))
            table.setItem(r, 1, QTableWidgetItem(desc))
        c_keys.body_layout.addWidget(table)
        c_keys.register_keywords("keyboard", "hotkeys", "keys", "controls", "shortcuts")

        c_about = SettingsCard(
            f"About LuminaSaver {__version__}",
            "Cross-platform photo & video screensaver built with Python, PySide6 (Qt6), Pillow, and libmpv/QtMultimedia/PyAV.",
        )
        btn_open_dir = QPushButton("Open Config & Data Folder", c_about)
        btn_open_dir.setObjectName("secondaryBtn")
        btn_open_dir.clicked.connect(self._open_config_dir)
        c_about.body_layout.addWidget(btn_open_dir, 0, Qt.AlignmentFlag.AlignLeft)
        c_about.register_keywords("about", "version", "config", "folder", "data")

        return [c_keys, c_about]

    # ------------------------------------------------------------------
    # Folder Chips Helpers
    # ------------------------------------------------------------------

    def _render_folder_chips(self) -> None:
        while self.chips_layout.count():
            item = self.chips_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not self._folders:
            lbl = QLabel("No folders added yet. Click '+ Add Folder...' to select media.", self.chips_container)
            lbl.setObjectName("mutedLabel")
            self.chips_layout.addWidget(lbl)
            return

        for path in self._folders:
            chip = QFrame(self.chips_container)
            chip.setObjectName("folderChip")
            cl = QHBoxLayout(chip)
            cl.setContentsMargins(12, 8, 10, 8)
            cl.setSpacing(10)

            lbl = QLabel(path, chip)
            lbl.setWordWrap(True)
            btn_rm = QPushButton("Remove", chip)
            btn_rm.setObjectName("dangerBtn")
            btn_rm.clicked.connect(lambda _=False, p=path: self._remove_folder(p))

            cl.addWidget(lbl, 1)
            cl.addWidget(btn_rm)
            self.chips_layout.addWidget(chip)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Photo/Video Folder or Network Share")
        if folder and folder not in self._folders:
            self._folders.append(folder)
            self._render_folder_chips()
            self._schedule_autosave()

    def _remove_folder(self, path: str) -> None:
        if path in self._folders:
            self._folders.remove(path)
            self._render_folder_chips()
            self._schedule_autosave()

    # ------------------------------------------------------------------
    # Load / Collect / Save Values
    # ------------------------------------------------------------------

    @staticmethod
    def _set_combo_data(combo: QComboBox, value: Any) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _load_values(self) -> None:
        c = self.config
        self._set_combo_data(self.combo_theme, c.get("ui_theme", "dark"))
        self._set_combo_data(self.combo_ui_scale, int(c.get("ui_scale_percent", 0) or 0))

        self._folders = list(c.media_directories)
        self._render_folder_chips()
        self.txt_excluded.setPlainText("\n".join(c.get("excluded_subfolders", [])))
        self.chk_subfolders.setChecked(bool(c.get("include_subfolders", True)))
        self.chk_ignore_hidden_files.setChecked(bool(c.get("ignore_hidden_files", True)))
        self.chk_ignore_hidden_folders.setChecked(bool(c.get("ignore_hidden_folders", True)))
        self.spin_reindex.setValue(int(c.get("auto_reindex_minutes", 15)))

        self.spin_dur.setValue(float(c.get("image_duration", 6.0)))
        self.spin_dur_max.setValue(float(c.get("image_duration_max", 12.0)))
        self.chk_shuffle.setChecked(c.get("display_order", "random") == "random")
        self.chk_variable_dur.setChecked(bool(c.get("variable_duration", False)))
        self._set_combo_data(self.combo_sort, c.get("sequential_sort_by", "path"))

        self._set_combo_data(self.combo_trans, c.get("transition_type", "fade_to_black"))
        fade_ms = int(c.get("transition_duration_ms", int(float(c.get("transition_duration", 1.2)) * 1000)))
        fade_ms = max(200, min(4000, fade_ms))
        self.slider_fade_ms.setValue(fade_ms)
        self.lbl_fade_ms.setText(f"Fade Duration — {fade_ms} ms")
        self._bg_color = str(c.get("background_color", "#000000") or "#000000")
        self._update_bg_color_button()
        self.chk_trans_manual.setChecked(bool(c.get("transition_on_manual_nav", False)))

        self.chk_idle_tv.setChecked(bool(c.get("idle_tv_mode", False)))
        self.spin_idle_interval.setValue(int(c.get("idle_tv_interval_seconds", 120)))
        self._set_combo_data(self.combo_idle_fill, c.get("idle_tv_fill_mode", "smart"))
        self.spin_idle_fade.setValue(int(c.get("idle_tv_fade_ms", 1800)))
        self.chk_idle_videos.setChecked(bool(c.get("idle_tv_include_videos", False)))
        self._set_combo_data(self.combo_idle_clock_fmt, c.get("idle_tv_clock_format", "auto"))
        self._set_combo_data(self.combo_idle_corner, c.get("idle_tv_corner", "bottom_right"))
        self.chk_idle_show_clock.setChecked(bool(c.get("idle_tv_show_clock", True)))
        self.chk_idle_show_date.setChecked(bool(c.get("idle_tv_show_date", True)))
        self.chk_idle_scrim.setChecked(bool(c.get("idle_tv_scrim", True)))
        self.chk_idle_weather.setChecked(bool(c.get("idle_tv_show_weather", True)))
        self.edit_idle_location.setText(str(c.get("idle_tv_location_query", "") or ""))
        self._set_combo_data(self.combo_idle_temp_unit, c.get("idle_tv_temp_unit", "auto"))

        self._set_combo_data(self.combo_orient, c.get("orientation_filter", "all"))
        self.spin_min_ar.setValue(float(c.get("min_aspect_ratio", 0.0)))
        self.spin_max_ar.setValue(float(c.get("max_aspect_ratio", 0.0)))
        self._set_combo_data(self.combo_res, c.get("min_resolution", "none"))
        self._update_aspect_fields_visibility()

        self._set_combo_data(self.combo_fit, c.get("image_fit_mode", "contain"))
        self.chk_stretch.setChecked(bool(c.get("stretch_small_images", False)))
        self.edit_img_exts.setText(", ".join(c.get("image_extensions", [])))
        self._set_combo_data(self.combo_vmode, c.get("video_duration_mode", "full"))
        self.spin_max_vid.setValue(float(c.get("max_video_duration_seconds", 180.0)))
        self.chk_mute.setChecked(bool(c.get("mute_videos", False)))
        self.chk_hwaccel.setChecked(bool(c.get("enable_hardware_acceleration", True)))
        self.edit_vid_exts.setText(", ".join(c.get("video_extensions", [])))

        self._set_combo_data(self.combo_wmode, c.get("window_mode", "fullscreen"))
        self._set_combo_data(self.combo_mmon, c.get("multi_monitor_mode", "dual_independent"))
        self.chk_interlock.setChecked(bool(c.get("interlocked_multi_monitor", True)))
        self.chk_prevent_sleep.setChecked(bool(c.get("prevent_display_sleep", True)))

        self._set_combo_data(self.combo_overlay, c.get("overlay_mode", "full"))
        self._set_combo_data(self.combo_hud_style, c.get("hud_style", "white_shadow"))
        self._set_combo_data(self.combo_clock_mode, c.get("clock_mode", "none"))
        self.edit_clock_fmt.setText(str(c.get("clock_format", "%H:%M")))
        self.chk_show_filename.setChecked(bool(c.get("show_filename", True)))
        self.chk_show_metadata.setChecked(bool(c.get("show_metadata", True)))
        self.chk_show_counter.setChecked(bool(c.get("show_counter", True)))
        self.chk_progress.setChecked(bool(c.get("show_progress_bar", True)))

        self._set_combo_data(self.combo_mouse_sens, c.get("mouse_sensitivity", "medium"))
        self.chk_only_esc.setChecked(bool(c.get("only_escape_exits", False)))
        self.chk_browse_mouse.setChecked(bool(c.get("browse_with_mouse", False)))

    @staticmethod
    def _parse_exts(raw: str) -> List[str]:
        exts = []
        for part in (raw or "").split(","):
            s = part.strip().lower()
            if not s:
                continue
            if not s.startswith("."):
                s = "." + s
            if s not in exts:
                exts.append(s)
        return exts

    def collect_updates(self) -> Dict[str, Any]:
        fade_ms = int(self.slider_fade_ms.value())
        excluded = [
            line.strip()
            for line in self.txt_excluded.toPlainText().splitlines()
            if line.strip()
        ]
        min_dur = float(self.spin_dur.value())
        max_dur = max(min_dur, float(self.spin_dur_max.value()))

        return {
            "ui_theme": self.combo_theme.currentData(),
            "ui_scale_percent": int(self.combo_ui_scale.currentData() or 0),
            "media_directories": list(self._folders),
            "excluded_subfolders": excluded,
            "include_subfolders": self.chk_subfolders.isChecked(),
            "ignore_hidden_files": self.chk_ignore_hidden_files.isChecked(),
            "ignore_hidden_folders": self.chk_ignore_hidden_folders.isChecked(),
            "auto_reindex_minutes": int(self.spin_reindex.value()),
            "image_duration": min_dur,
            "image_duration_max": max_dur,
            "variable_duration": self.chk_variable_dur.isChecked(),
            "display_order": "random" if self.chk_shuffle.isChecked() else "sequential",
            "sequential_sort_by": self.combo_sort.currentData(),
            "transition_type": self.combo_trans.currentData(),
            "transition_duration_ms": fade_ms,
            "transition_duration": fade_ms / 1000.0,
            "background_color": self._bg_color,
            "transition_on_manual_nav": self.chk_trans_manual.isChecked(),
            "idle_tv_mode": self.chk_idle_tv.isChecked(),
            "idle_tv_interval_seconds": int(self.spin_idle_interval.value()),
            "idle_tv_fill_mode": self.combo_idle_fill.currentData(),
            "idle_tv_fade_ms": int(self.spin_idle_fade.value()),
            "idle_tv_include_videos": self.chk_idle_videos.isChecked(),
            "idle_tv_clock_format": self.combo_idle_clock_fmt.currentData(),
            "idle_tv_corner": self.combo_idle_corner.currentData(),
            "idle_tv_show_clock": self.chk_idle_show_clock.isChecked(),
            "idle_tv_show_date": self.chk_idle_show_date.isChecked(),
            "idle_tv_scrim": self.chk_idle_scrim.isChecked(),
            "idle_tv_show_weather": self.chk_idle_weather.isChecked(),
            "idle_tv_location_query": self.edit_idle_location.text().strip(),
            "idle_tv_temp_unit": self.combo_idle_temp_unit.currentData(),
            "orientation_filter": self.combo_orient.currentData(),
            "min_aspect_ratio": float(self.spin_min_ar.value()),
            "max_aspect_ratio": float(self.spin_max_ar.value()),
            "min_resolution": self.combo_res.currentData(),
            "image_fit_mode": self.combo_fit.currentData(),
            "stretch_small_images": self.chk_stretch.isChecked(),
            "image_extensions": self._parse_exts(self.edit_img_exts.text()),
            "video_duration_mode": self.combo_vmode.currentData(),
            "max_video_duration_seconds": float(self.spin_max_vid.value()),
            "mute_videos": self.chk_mute.isChecked(),
            "enable_hardware_acceleration": self.chk_hwaccel.isChecked(),
            "video_extensions": self._parse_exts(self.edit_vid_exts.text()),
            "window_mode": self.combo_wmode.currentData(),
            "multi_monitor_mode": self.combo_mmon.currentData(),
            "interlocked_multi_monitor": self.chk_interlock.isChecked(),
            "prevent_display_sleep": self.chk_prevent_sleep.isChecked(),
            "overlay_mode": self.combo_overlay.currentData(),
            "hud_style": self.combo_hud_style.currentData(),
            "clock_mode": self.combo_clock_mode.currentData(),
            "clock_format": self.edit_clock_fmt.text().strip() or "%H:%M",
            "show_filename": self.chk_show_filename.isChecked(),
            "show_metadata": self.chk_show_metadata.isChecked(),
            "show_counter": self.chk_show_counter.isChecked(),
            "show_progress_bar": self.chk_progress.isChecked(),
            "mouse_sensitivity": self.combo_mouse_sens.currentData(),
            "only_escape_exits": self.chk_only_esc.isChecked(),
            "browse_with_mouse": self.chk_browse_mouse.isChecked(),
        }

    def save_now(self) -> bool:
        """Persists all current UI settings immediately."""
        self._autosave_timer.stop()
        updates = self.collect_updates()
        if hasattr(self.config, "update_many"):
            ok = self.config.update_many(updates)
        else:
            for k, v in updates.items():
                self.config.set(k, v)
            ok = True
        self._dirty = False
        stamp = datetime.now().strftime("%H:%M:%S")
        self.lbl_save_status.setText(f"Saved at {stamp}" if ok else "Save failed")
        self.lbl_save_status.setProperty("saved", "true" if ok else "false")
        self.lbl_save_status.style().unpolish(self.lbl_save_status)
        self.lbl_save_status.style().polish(self.lbl_save_status)
        return ok

    def _schedule_autosave(self) -> None:
        if self._loading:
            return
        self._dirty = True
        self.lbl_save_status.setText("Saving changes...")
        self.lbl_save_status.setProperty("saved", "false")
        self.lbl_save_status.style().unpolish(self.lbl_save_status)
        self.lbl_save_status.style().polish(self.lbl_save_status)
        self._autosave_timer.start()

    def _flush_autosave(self) -> None:
        if self._dirty:
            self.save_now()

    def _on_save_clicked(self) -> None:
        self.save_now()

    def _on_launch(self) -> None:
        self.save_now()
        self.accept()

    # ------------------------------------------------------------------
    # Dynamic UI Handlers
    # ------------------------------------------------------------------

    def _wire_signals(self) -> None:
        self.combo_theme.currentIndexChanged.connect(self._on_theme_changed)
        self.combo_ui_scale.currentIndexChanged.connect(self._on_theme_changed)
        self.search_input.textChanged.connect(self._on_search_changed)

        self.combo_orient.currentIndexChanged.connect(self._on_filter_changed)
        self.combo_res.currentIndexChanged.connect(self._refresh_filter_match_badge)
        self.spin_min_ar.valueChanged.connect(self._refresh_filter_match_badge)
        self.spin_max_ar.valueChanged.connect(self._refresh_filter_match_badge)
        self.chk_idle_tv.toggled.connect(self._refresh_filter_match_badge)
        self.chk_idle_videos.toggled.connect(self._refresh_filter_match_badge)

        for cb in (
            self.chk_subfolders, self.chk_ignore_hidden_files, self.chk_ignore_hidden_folders,
            self.chk_shuffle, self.chk_variable_dur, self.chk_trans_manual,
            self.chk_idle_tv, self.chk_idle_videos, self.chk_idle_show_clock,
            self.chk_idle_show_date, self.chk_idle_scrim, self.chk_idle_weather,
            self.chk_stretch, self.chk_mute, self.chk_hwaccel,
            self.chk_interlock, self.chk_prevent_sleep,
            self.chk_show_filename, self.chk_show_metadata, self.chk_show_counter,
            self.chk_progress, self.chk_only_esc, self.chk_browse_mouse,
        ):
            cb.toggled.connect(lambda _=False: self._schedule_autosave())

        for combo in (
            self.combo_sort, self.combo_trans, self.combo_idle_fill,
            self.combo_idle_clock_fmt, self.combo_idle_corner, self.combo_idle_temp_unit,
            self.combo_orient, self.combo_res, self.combo_fit, self.combo_vmode,
            self.combo_wmode, self.combo_mmon, self.combo_overlay,
            self.combo_hud_style, self.combo_clock_mode, self.combo_mouse_sens,
        ):
            combo.currentIndexChanged.connect(lambda _=0: self._schedule_autosave())

        for spin in (
            self.spin_reindex, self.spin_dur, self.spin_dur_max,
            self.spin_idle_interval, self.spin_idle_fade,
            self.spin_min_ar, self.spin_max_ar, self.spin_max_vid,
        ):
            spin.valueChanged.connect(lambda _=0: self._schedule_autosave())

        self.slider_fade_ms.valueChanged.connect(lambda _=0: self._schedule_autosave())
        self.txt_excluded.textChanged.connect(self._schedule_autosave)
        self.edit_idle_location.textChanged.connect(lambda _="": self._schedule_autosave())
        self.edit_img_exts.textChanged.connect(lambda _="": self._schedule_autosave())
        self.edit_vid_exts.textChanged.connect(lambda _="": self._schedule_autosave())
        self.edit_clock_fmt.textChanged.connect(lambda _="": self._schedule_autosave())

    def _on_theme_changed(self, _index: int = 0) -> None:
        self._apply_theme_and_scale()
        self._schedule_autosave()

    def _apply_theme_and_scale(self) -> None:
        theme = str(self.combo_theme.currentData() or "dark")
        scale_pct = int(self.combo_ui_scale.currentData() or 0)
        self.setStyleSheet(build_stylesheet(theme, scale_pct))

    def _update_bg_color_button(self) -> None:
        c = QColor(self._bg_color)
        if not c.isValid():
            c = QColor("#000000")
            self._bg_color = "#000000"
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        fg = "#000000" if lum > 140 else "#ffffff"
        self.btn_bg_color.setText(self._bg_color.upper())
        self.btn_bg_color.setStyleSheet(
            f"background-color: {self._bg_color}; color: {fg}; border: 1px solid #6b7280; border-radius: 7px; padding: 6px 14px; font-weight: 600;"
        )

    def _pick_bg_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._bg_color), self, "Select Background Color")
        if chosen.isValid():
            self._bg_color = chosen.name()
            self._update_bg_color_button()
            self._schedule_autosave()

    def _on_filter_changed(self, _idx: int = 0) -> None:
        self._update_aspect_fields_visibility()
        self._refresh_filter_match_badge()

    def _update_aspect_fields_visibility(self) -> None:
        is_custom = self.combo_orient.currentData() == "custom_ratio"
        self.field_min_ar.setVisible(is_custom)
        self.field_max_ar.setVisible(is_custom)

    def _on_search_changed(self, query: str) -> None:
        q = (query or "").strip().lower()
        self._restore_cards_to_tabs()
        if not q:
            self.stack.setCurrentIndex(self._current_tab)
            self.lbl_page_title.setText(self.tab_titles[self._current_tab])
            return

        matches = []
        for tab_idx, card in self.all_cards:
            if q in card.search_text:
                matches.append((tab_idx, card))

        self._search_lbl_empty.setVisible(len(matches) == 0)
        insert_pos = 0
        for _tab_idx, card in matches:
            self._search_layout.insertWidget(insert_pos, card)
            card.show()
            insert_pos += 1

        self.stack.setCurrentIndex(self._search_page_index)
        self.lbl_page_title.setText(f'Search: "{query.strip()}"')

    def _restore_cards_to_tabs(self) -> None:
        for tab_idx, card in self.all_cards:
            scroll = self.stack.widget(tab_idx)
            if isinstance(scroll, QScrollArea) and scroll.widget() is not None:
                layout = scroll.widget().layout()
                if layout is not None and layout.indexOf(card) == -1:
                    # Insert before trailing stretch
                    layout.insertWidget(max(0, layout.count() - 1), card)
                    card.show()

    def _refresh_index_status(self) -> None:
        if self.indexer is None:
            self.lbl_index_status.setText("Media index ready on launch")
            return
        try:
            stats = self.indexer.get_index_stats()
            total = stats.get("total", 0)
            indexed = stats.get("indexed", 0)
            self.lbl_index_status.setText(f"{indexed:,} / {total:,} media ready")
        except Exception:
            self.lbl_index_status.setText("Index unavailable")

    def _refresh_filter_match_badge(self) -> None:
        if self.indexer is None:
            self.lbl_filter_match.setText("Matching: —")
            return
        try:
            screen = QGuiApplication.primaryScreen()
            mw, mh = (screen.geometry().width(), screen.geometry().height()) if screen else (1920, 1080)
            images_only = self.chk_idle_tv.isChecked() and not self.chk_idle_videos.isChecked()
            count = self.indexer.get_total_count(
                min_res=str(self.combo_res.currentData() or "none"),
                orientation=str(self.combo_orient.currentData() or "all"),
                min_aspect_ratio=float(self.spin_min_ar.value()),
                max_aspect_ratio=float(self.spin_max_ar.value()),
                monitor_width=mw,
                monitor_height=mh,
                images_only=images_only,
            )
            self.lbl_filter_match.setText(f"Matching: {count:,}")
        except Exception:
            self.lbl_filter_match.setText("Matching: —")

    def _force_reindex(self) -> None:
        self.save_now()
        indexer = MediaIndexer(
            db_path=self.config.get("cache_db_path"),
            media_dirs=self.config.media_directories,
            image_exts=self.config.get("image_extensions"),
            video_exts=self.config.get("video_extensions"),
        )
        total = indexer.scan_directories(
            excluded_subfolders=self.config.get("excluded_subfolders", []),
            ignore_hidden_files=self.config.get("ignore_hidden_files", True),
            ignore_hidden_folders=self.config.get("ignore_hidden_folders", True),
            include_subfolders=self.config.get("include_subfolders", True),
        )
        self.indexer = indexer
        self._refresh_index_status()
        self._refresh_filter_match_badge()
        QMessageBox.information(self, "Library Re-Indexed", f"Re-indexed library! Discovered {total:,} media files.")

    def _on_test_weather(self) -> None:
        if self._weather_worker is not None and self._weather_worker.isRunning():
            return
        self.save_now()
        self.btn_test_weather.setEnabled(False)
        self.lbl_weather_status.setText("Contacting Open-Meteo...")

        service = IdleTvWeatherService(self.config)
        self._weather_worker = WeatherFetchWorker(service, parent=self)
        self._weather_worker.finished_result.connect(self._on_weather_result)
        self._weather_worker.start()

    def _on_weather_result(self, ok: bool, error: str, label: str, snapshot: Any) -> None:
        self.btn_test_weather.setEnabled(True)
        if ok and snapshot is not None:
            from lumina_saver.idle_tv import OpenMeteoClient
            _, desc = OpenMeteoClient.describe(snapshot.weather_code)
            temp = OpenMeteoClient.format_temperature(
                snapshot.temperature_c,
                self.config.get("idle_tv_temp_unit", "auto"),
            )
            self.lbl_weather_status.setText(f"{label}: {temp} · {desc}")
        else:
            self.lbl_weather_status.setText(f"Failed: {error or 'Unknown error'}")

    def _open_config_dir(self) -> None:
        path = str(self.config.config_dir)
        if os.path.exists(path):
            if sys.platform == "win32":
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])

    # ------------------------------------------------------------------
    # Clean Shutdown (always flush pending debounced save)
    # ------------------------------------------------------------------

    def _cleanup_before_close(self) -> None:
        self._status_timer.stop()
        self._restore_cards_to_tabs()
        self._flush_autosave()

    def accept(self) -> None:
        self._cleanup_before_close()
        super().accept()

    def reject(self) -> None:
        self._cleanup_before_close()
        super().reject()

    def closeEvent(self, event) -> None:
        self._cleanup_before_close()
        super().closeEvent(event)
