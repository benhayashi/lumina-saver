import json
import os
import tempfile
from pathlib import Path
from typing import List, Dict, Any

DEFAULT_CONFIG = {
    "media_directories": [
        "C:\\lumina" if os.name == "nt" else str(Path.home() / "lumina")
    ],
    # UI & Theme
    "ui_theme": "dark",                   # options: "dark", "light"
    "ui_scale_percent": 0,                # 0 = Auto (OS DPI), or 100..200
    # Scanning
    "include_subfolders": True,
    "excluded_subfolders": [],
    "ignore_hidden_files": True,
    "ignore_hidden_folders": True,
    "auto_reindex_minutes": 15,           # Background auto re-indexing interval in minutes (0 to disable)
    # Window & Multi-Monitor
    "window_mode": "fullscreen",          # options: "fullscreen", "windowed"
    "multi_monitor_mode": "dual_independent", # options: "dual_independent", "primary_only", "span"
    "interlocked_multi_monitor": True,    # Interlocked arrow keys across multi-monitors
    "prevent_display_sleep": True,        # Keep screen awake past OS display sleep / screen saver timeout
    # Slideshow & Transitions
    "image_duration": 6.0,
    "image_duration_max": 12.0,
    "variable_duration": False,
    "transition_duration": 1.2,
    "transition_duration_ms": 1200,
    "transition_type": "fade_to_black",   # options: "fade_to_black", "crossfade", "kenburns", "none"
    "background_color": "#000000",
    "transition_on_manual_nav": False,
    "display_order": "random",            # options: "random", "sequential"
    "sequential_sort_by": "path",         # options: "path", "modified", "size", "id"
    "last_sequential_id": 0,              # Last played ID for sequential resume
    # Scaling & Filters
    "image_fit_mode": "contain",          # options: "contain", "cover", "blur"
    "stretch_small_images": False,
    "min_resolution": "none",             # options: "none", "720p", "1080p", "4k"
    "orientation_filter": "all",          # options: "all", "landscape", "portrait", "square", "match_monitor", "custom_ratio"
    "min_aspect_ratio": 0.0,
    "max_aspect_ratio": 0.0,
    # HUD Overlay
    "overlay_mode": "full",               # options: "full", "minimal", "off"
    "hud_style": "white_shadow",          # options: "white_shadow", "white_plain", "black_plain", "frosted_dark", "frosted_light"
    "show_filename": True,
    "show_metadata": True,
    "show_counter": True,
    "show_progress_bar": True,
    "clock_mode": "none",                 # options: "none", "current", "elapsed"
    "clock_format": "%H:%M",
    # Input
    "mouse_sensitivity": "medium",        # options: "high", "medium", "low", "none"
    "only_escape_exits": False,
    "browse_with_mouse": False,
    # Video
    "mute_videos": False,
    "video_duration_mode": "full",        # options: "full", "photo_duration", "custom"
    "max_video_duration_seconds": 180.0,
    "enable_hardware_acceleration": True,
    # Idle TV Mode (opt-in, strictly off by default)
    "idle_tv_mode": False,
    "idle_tv_interval_seconds": 120,
    "idle_tv_fill_mode": "smart",         # options: "smart", "blur", "cover", "contain"
    "idle_tv_fade_ms": 1800,
    "idle_tv_include_videos": False,
    "idle_tv_show_clock": True,
    "idle_tv_show_date": True,
    "idle_tv_clock_format": "auto",       # options: "auto", "12", "24"
    "idle_tv_corner": "bottom_right",     # options: "bottom_right", "bottom_left"
    "idle_tv_scrim": True,
    "idle_tv_show_weather": True,
    "idle_tv_location_query": "",
    "idle_tv_temp_unit": "auto",          # options: "auto", "f", "c"
    "idle_tv_lat": "",
    "idle_tv_lon": "",
    "idle_tv_location_label": "",
    "idle_tv_resolved_for": "",
    "idle_tv_resolved_at_unix": 0,
    # Extensions & Cache
    "image_extensions": [
        ".jpg", ".jpeg", ".jxl", ".heic", ".heif", ".avif",
        ".png", ".webp", ".bmp", ".tiff", ".tif", ".cr2", ".nef", ".arw"
    ],
    "video_extensions": [
        ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".m4v", ".flv"
    ],
    "cache_db_path": str(Path.home() / ".lumina_saver" / "media_index.db")
}

class ConfigManager:
    """Manages application settings persisted in user appdata JSON."""

    def __init__(self, config_filename: str = "config.json"):
        self.config_dir = Path.home() / ".lumina_saver"
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_file = self.config_dir / config_filename
        self.data: Dict[str, Any] = self.load_config()

    def load_config(self) -> Dict[str, Any]:
        if self.config_file.exists():
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    user_data = json.load(f)
                    config = DEFAULT_CONFIG.copy()
                    config.update(user_data)
                    return config
            except Exception as e:
                print(f"[Config] Error reading {self.config_file}: {e}. Using defaults.")
        return DEFAULT_CONFIG.copy()

    def save_config(self) -> bool:
        tmp_path = None
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(
                dir=str(self.config_dir),
                prefix=".config_",
                suffix=".tmp"
            )
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.config_file)
            return True
        except Exception as e:
            print(f"[Config] Failed to save config: {e}")
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            return False

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any):
        self.data[key] = value
        self.save_config()

    def update_many(self, updates: Dict[str, Any]) -> bool:
        self.data.update(updates)
        return self.save_config()

    @property
    def media_directories(self) -> List[str]:
        return self.data.get("media_directories", [])

    @property
    def image_duration(self) -> float:
        return float(self.data.get("image_duration", 6.0))

    @property
    def transition_type(self) -> str:
        return str(self.data.get("transition_type", "fade_to_black"))

    @property
    def overlay_mode(self) -> str:
        return str(self.data.get("overlay_mode", "full"))
