"""Opt-in Idle TV Mode (Google TV / Immich Kiosk style) for LuminaSaver.

Includes:
- IdleTvLayoutPlanner: Smart crop-loss calculator for cover vs blurred backdrop.
- IdleTvBackdropComposer: Fast 256px-working-buffer ambient frame composer + LRU disk cache.
- OpenMeteoClient: Keyless Open-Meteo weather/geocoding & ipwho.is IP location client.
- IdleTvWeatherService & WeatherFetchWorker: Cached background weather fetcher (zero calls when off).
- IdleTvPanelState & build_idle_tv_panel_state: Value-equatable HUD state with 10-min OLED pixel shift.
"""

from __future__ import annotations

import hashlib
import json
import locale
import os
import tempfile
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps
from PySide6.QtCore import QThread, Signal

try:
    from lumina_saver import __version__
except Exception:
    __version__ = "2.0.0"


# ---------------------------------------------------------------------------
# Layout Planner
# ---------------------------------------------------------------------------

class IdleTvLayoutPlanner:
    """Chooses cover, blurred backdrop, or plain contain for a given media item and display."""

    SMART_MAX_CROP_LOSS = 0.20
    COVER_ALIGN_Y = -0.35

    @staticmethod
    def parse_mode(value: Optional[str]) -> str:
        norm = (value or "").strip().lower()
        if norm in ("blur", "cover", "contain"):
            return norm
        return "smart"

    @staticmethod
    def crop_loss(media_w: int, media_h: int, screen_w: int, screen_h: int) -> float:
        """Fraction (0..1) of the image cropped when scaled to cover the screen."""
        if media_w <= 0 or media_h <= 0 or screen_w <= 0 or screen_h <= 0:
            return 1.0
        media_aspect = media_w / media_h
        screen_aspect = screen_w / screen_h
        ratio = min(media_aspect, screen_aspect) / max(media_aspect, screen_aspect)
        return 1.0 - ratio

    @classmethod
    def plan(
        cls,
        mode: Optional[str],
        media_w: int,
        media_h: int,
        screen_w: int,
        screen_h: int,
        is_video: bool = False,
    ) -> str:
        """Returns 'cover', 'contain_with_backdrop', or 'contain'."""
        parsed = cls.parse_mode(mode)
        # Videos are never pre-composited with blurred backdrops; fall back to plain contain.
        fallback = "contain" if is_video else "contain_with_backdrop"

        if parsed == "contain":
            return "contain"
        if parsed == "cover":
            return "cover"
        if parsed == "blur":
            return fallback

        # Smart mode: cover only when crop loss is <= 20%
        if media_w <= 0 or media_h <= 0:
            return fallback
        if cls.crop_loss(media_w, media_h, screen_w, screen_h) <= cls.SMART_MAX_CROP_LOSS:
            return "cover"
        return fallback


# ---------------------------------------------------------------------------
# Ambient Backdrop Composer
# ---------------------------------------------------------------------------

class IdleTvBackdropComposer:
    """Composes screen-sized blurred ambient backdrops and top-biased cover frames."""

    CACHE_VERSION = 2
    MAX_CACHED_FRAMES = 48
    BACKDROP_WORKING_WIDTH = 256
    BACKDROP_BLUR_RADIUS = 14
    BACKDROP_BRIGHTNESS = 0.64
    BACKDROP_SATURATION = 1.08

    @staticmethod
    def _default_cache_dir() -> Path:
        return Path.home() / ".lumina_saver" / "media_cache" / "idle"

    @classmethod
    def get_cache_path(
        cls,
        source_path: str,
        width: int,
        height: int,
        cache_dir: Optional[str] = None,
    ) -> str:
        st = os.stat(source_path)
        key = f"{cls.CACHE_VERSION}|{os.path.abspath(source_path)}|{st.st_mtime_ns}|{st.st_size}|{width}x{height}"
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        target_dir = Path(cache_dir) if cache_dir else cls._default_cache_dir()
        return str(target_dir / f"{digest}.jpg")

    @classmethod
    def _to_rgb(cls, photo: Image.Image) -> Image.Image:
        if photo.mode == "RGB":
            return photo.copy()
        if photo.mode in ("RGBA", "LA") or (photo.mode == "P" and "transparency" in photo.info):
            rgba = photo.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (0, 0, 0))
            bg.paste(rgba, mask=rgba.split()[3])
            return bg
        return photo.convert("RGB")

    @classmethod
    def compose_image(cls, photo: Image.Image, width: int, height: int) -> Image.Image:
        """Composes sharp contained foreground over a darkened blurred full-screen backdrop."""
        if width <= 0 or height <= 0:
            raise ValueError("Target dimensions must be positive.")

        src = cls._to_rgb(photo)

        # 1) Fit foreground within target screen bounds preserving aspect ratio
        scale = min(width / src.width, height / src.height)
        fg_w = max(1, int(round(src.width * scale)))
        fg_h = max(1, int(round(src.height * scale)))
        if (fg_w, fg_h) != src.size:
            fg = src.resize((fg_w, fg_h), Image.Resampling.LANCZOS)
        else:
            fg = src

        # 2) Build blurred backdrop on a small 256px working buffer, then bilinear-upscale
        working_w = cls.BACKDROP_WORKING_WIDTH
        working_h = max(8, int(round(working_w * (height / width))))
        backdrop = ImageOps.fit(
            src,
            (working_w, working_h),
            method=Image.Resampling.BILINEAR,
            centering=(0.5, 0.5),
        )
        backdrop = backdrop.filter(ImageFilter.GaussianBlur(radius=cls.BACKDROP_BLUR_RADIUS))
        backdrop = ImageEnhance.Brightness(backdrop).enhance(cls.BACKDROP_BRIGHTNESS)
        backdrop = ImageEnhance.Color(backdrop).enhance(cls.BACKDROP_SATURATION)
        backdrop = backdrop.resize((width, height), Image.Resampling.BILINEAR)

        fg_x = (width - fg.width) // 2
        fg_y = (height - fg.height) // 2

        # 3) Subtle dark separation border behind foreground when it doesn't fill the frame
        if fg.width < width or fg.height < height:
            overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            draw.rectangle(
                [
                    max(0, fg_x - 6),
                    max(0, fg_y - 6),
                    min(width, fg_x + fg.width + 6),
                    min(height, fg_y + fg.height + 6),
                ],
                fill=(0, 0, 0, 56),
            )
            backdrop = Image.alpha_composite(backdrop.convert("RGBA"), overlay).convert("RGB")

        backdrop.paste(fg, (fg_x, fg_y))
        return backdrop

    @classmethod
    def compose_for_layout(
        cls,
        photo: Image.Image,
        width: int,
        height: int,
        layout: str,
        stretch_small: bool = False,
    ) -> Image.Image:
        """Prepares a display-ready PIL Image for 'contain', 'cover', or 'contain_with_backdrop'/'blur'."""
        if width <= 0 or height <= 0:
            return cls._to_rgb(photo)

        norm = (layout or "contain").strip().lower()
        if norm in ("contain_with_backdrop", "blur"):
            return cls.compose_image(photo, width, height)

        src = cls._to_rgb(photo)
        if norm == "cover":
            scale = max(width / src.width, height / src.height)
            scaled_w = max(width, int(round(src.width * scale)))
            scaled_h = max(height, int(round(src.height * scale)))
            resized = src.resize((scaled_w, scaled_h), Image.Resampling.LANCZOS)
            left = max(0, (scaled_w - width) // 2)
            # Mild top bias so heads/faces stay in frame on landscape crops
            extra_y = max(0, scaled_h - height)
            top = max(0, min(extra_y, int(extra_y * (1.0 + IdleTvLayoutPlanner.COVER_ALIGN_Y) / 2.0)))
            return resized.crop((left, top, left + width, top + height))

        # Default: contain
        scale = min(width / src.width, height / src.height)
        if not stretch_small and scale >= 1.0:
            return src
        target_w = max(1, int(round(src.width * scale)))
        target_h = max(1, int(round(src.height * scale)))
        return src.resize((target_w, target_h), Image.Resampling.LANCZOS)

    @classmethod
    def ensure_composite(
        cls,
        source_path: str,
        width: int,
        height: int,
        cache_dir: Optional[str] = None,
    ) -> str:
        """Returns path to a cached ambient composite JPEG, creating and LRU-trimming as needed."""
        if not source_path or not os.path.exists(source_path):
            raise FileNotFoundError(f"Source media not found: {source_path}")
        if width <= 0 or height <= 0:
            raise ValueError("Target size must be positive.")

        cache_path = cls.get_cache_path(source_path, width, height, cache_dir=cache_dir)
        if os.path.exists(cache_path):
            try:
                os.utime(cache_path, None)
            except OSError:
                pass
            return cache_path

        target_dir = Path(cache_path).parent
        target_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = None
        try:
            from lumina_saver.media_loader import MediaLoader
            pil_img = MediaLoader.load_pil_image(source_path)
            if pil_img is None:
                with Image.open(source_path) as raw:
                    raw.load()
                    pil_img = ImageOps.exif_transpose(raw).copy()

            frame = cls.compose_image(pil_img, width, height)
            fd, tmp_path = tempfile.mkstemp(dir=str(target_dir), prefix=".idle_", suffix=".tmp")
            os.close(fd)
            frame.save(tmp_path, format="JPEG", quality=92)
            os.replace(tmp_path, cache_path)
            tmp_path = None
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

        cls._trim_cache(target_dir)
        return cache_path

    @classmethod
    def _trim_cache(cls, target_dir: Path) -> None:
        try:
            files = sorted(
                target_dir.glob("*.jpg"),
                key=lambda p: p.stat().st_atime,
            )
            excess = len(files) - cls.MAX_CACHED_FRAMES
            if excess > 0:
                for old in files[:excess]:
                    try:
                        old.unlink()
                    except OSError:
                        pass
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Open-Meteo Keyless Weather & Location Client
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class WeatherSnapshot:
    temperature_c: float
    weather_code: int
    is_day: bool
    fetched_utc: datetime


@dataclass(frozen=True)
class GeoLocation:
    latitude: float
    longitude: float
    label: str


class OpenMeteoClient:
    """Minimal, keyless weather & geolocation client using Open-Meteo and ipwho.is."""

    FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
    GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
    IP_LOCATE_URL = "https://ipwho.is/"
    USER_AGENT = f"LuminaSaver/{__version__} (+https://github.com/benhayashi/lumina-saver)"
    TIMEOUT_SECONDS = 10

    # ---------- Pure static parsers ----------

    @staticmethod
    def parse_current(json_str: str, now_utc: datetime) -> WeatherSnapshot:
        data = json.loads(json_str)
        cur = data.get("current")
        if not isinstance(cur, dict):
            raise ValueError("Weather response has no 'current' block.")
        temp = float(cur["temperature_2m"])
        code = int(cur.get("weather_code", 0))
        is_day = int(cur.get("is_day", 1)) != 0
        return WeatherSnapshot(
            temperature_c=temp,
            weather_code=code,
            is_day=is_day,
            fetched_utc=now_utc,
        )

    @classmethod
    def parse_geocode(cls, json_str: str) -> Optional[GeoLocation]:
        data = json.loads(json_str)
        results = data.get("results")
        if not isinstance(results, list) or not results:
            return None
        r = results[0]
        label = cls._build_label(r.get("name"), r.get("admin1"), r.get("country_code"))
        return GeoLocation(
            latitude=float(r["latitude"]),
            longitude=float(r["longitude"]),
            label=label,
        )

    @classmethod
    def parse_ip_location(cls, json_str: str) -> Optional[GeoLocation]:
        data = json.loads(json_str)
        if data.get("success") is False:
            return None
        if "latitude" not in data or "longitude" not in data:
            return None
        label = cls._build_label(data.get("city"), data.get("region"), data.get("country_code"))
        return GeoLocation(
            latitude=float(data["latitude"]),
            longitude=float(data["longitude"]),
            label=label,
        )

    @staticmethod
    def try_parse_coordinates(text: Optional[str]) -> Optional[GeoLocation]:
        """Accepts 'lat, lon' or 'lat; lon' input to skip geocoding."""
        if not text or not text.strip():
            return None
        raw = text.strip().replace(";", ",")
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        if len(parts) != 2:
            return None
        try:
            lat = float(parts[0])
            lon = float(parts[1])
        except ValueError:
            return None
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return None
        return GeoLocation(latitude=lat, longitude=lon, label=f"{lat:.3f}, {lon:.3f}")

    @staticmethod
    def _build_label(name: Optional[str], admin: Optional[str], country: Optional[str]) -> str:
        parts = []
        if name and name.strip():
            parts.append(name.strip())
        if admin and admin.strip() and (not name or admin.strip().lower() != name.strip().lower()):
            parts.append(admin.strip())
        if country and country.strip():
            parts.append(country.strip())
        return ", ".join(parts) if parts else "Unknown location"

    # ---------- Presentation helpers ----------

    @staticmethod
    def describe(code: int) -> Tuple[str, str]:
        """Maps an Open-Meteo WMO weather interpretation code to (icon_kind, description)."""
        if code == 0:
            return ("clear", "Clear")
        if code == 1:
            return ("clear", "Mostly clear")
        if code == 2:
            return ("partly_cloudy", "Partly cloudy")
        if code == 3:
            return ("cloudy", "Overcast")
        if code in (45, 48):
            return ("fog", "Fog")
        if code in (51, 53, 55):
            return ("drizzle", "Drizzle")
        if code in (56, 57):
            return ("drizzle", "Freezing drizzle")
        if code == 61:
            return ("rain", "Light rain")
        if code == 63:
            return ("rain", "Rain")
        if code == 65:
            return ("rain", "Heavy rain")
        if code in (66, 67):
            return ("rain", "Freezing rain")
        if code == 71:
            return ("snow", "Light snow")
        if code == 73:
            return ("snow", "Snow")
        if code == 75:
            return ("snow", "Heavy snow")
        if code == 77:
            return ("snow", "Snow grains")
        if code in (80, 81):
            return ("rain", "Rain showers")
        if code == 82:
            return ("rain", "Heavy showers")
        if code in (85, 86):
            return ("snow", "Snow showers")
        if code == 95:
            return ("thunder", "Thunderstorm")
        if code in (96, 99):
            return ("thunder", "Thunderstorm with hail")
        return ("cloudy", "Cloudy")

    @staticmethod
    def format_temperature(celsius: float, unit: Optional[str] = "auto") -> str:
        u = (unit or "auto").strip().lower()
        if u not in ("c", "f"):
            loc = ""
            try:
                loc = (locale.getlocale()[0] or "").upper()
            except Exception:
                loc = ""
            if not loc:
                loc = (os.environ.get("LANG") or os.environ.get("LC_ALL") or "").upper()
            # Regions using Fahrenheit: US, Liberia, Myanmar
            uses_f = any(tag in loc for tag in ("_US", "-US", "_LR", "-LR", "_MM", "-MM"))
            u = "f" if uses_f else "c"

        if u == "f":
            val = int(round(celsius * 9.0 / 5.0 + 32.0))
            return f"{val}°F"
        val = int(round(celsius))
        return f"{val}°C"

    # ---------- Network helpers ----------

    @classmethod
    def _default_get(cls, url: str) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": cls.USER_AGENT})
        with urllib.request.urlopen(req, timeout=cls.TIMEOUT_SECONDS) as resp:
            return resp.read().decode("utf-8")

    @classmethod
    def fetch_current(
        cls,
        latitude: float,
        longitude: float,
        fetcher: Optional[Callable[[str], str]] = None,
        now_utc: Optional[datetime] = None,
    ) -> WeatherSnapshot:
        url = (
            f"{cls.FORECAST_URL}?latitude={latitude:.4f}&longitude={longitude:.4f}"
            "&current=temperature_2m,weather_code,is_day&timezone=auto"
        )
        raw = (fetcher or cls._default_get)(url)
        return cls.parse_current(raw, now_utc or datetime.now(timezone.utc))

    @classmethod
    def geocode(
        cls,
        query: str,
        fetcher: Optional[Callable[[str], str]] = None,
    ) -> Optional[GeoLocation]:
        encoded = urllib.parse.quote(query.strip())
        url = f"{cls.GEOCODE_URL}?name={encoded}&count=1&language=en&format=json"
        raw = (fetcher or cls._default_get)(url)
        return cls.parse_geocode(raw)

    @classmethod
    def locate_by_ip(cls, fetcher: Optional[Callable[[str], str]] = None) -> Optional[GeoLocation]:
        raw = (fetcher or cls._default_get)(cls.IP_LOCATE_URL)
        return cls.parse_ip_location(raw)


# ---------------------------------------------------------------------------
# Weather Service & Background Worker
# ---------------------------------------------------------------------------

class IdleTvWeatherService:
    """Resolves/caches location and maintains the latest Open-Meteo weather snapshot."""

    MAX_SNAPSHOT_AGE = timedelta(hours=3)
    IP_LOCATION_LIFETIME = timedelta(days=7)
    REFRESH_INTERVAL_MS = 15 * 60 * 1000

    def __init__(
        self,
        config,
        fetcher: Optional[Callable[[str], str]] = None,
        utc_now: Optional[Callable[[], datetime]] = None,
    ):
        self.config = config
        self._fetcher = fetcher
        self._utc_now = utc_now or (lambda: datetime.now(timezone.utc))
        self._latest: Optional[WeatherSnapshot] = None
        self._lock = threading.Lock()
        self._refreshing = False

    @property
    def latest(self) -> Optional[WeatherSnapshot]:
        snap = self._latest
        if snap is None:
            return None
        if self._utc_now() - snap.fetched_utc <= self.MAX_SNAPSHOT_AGE:
            return snap
        return None

    def refresh(self) -> Tuple[bool, Optional[str], Optional[str], Optional[WeatherSnapshot]]:
        """Refreshes location (if uncached/stale) and current weather. Never raises."""
        with self._lock:
            if self._refreshing:
                return (False, "A refresh is already in progress.", None, self._latest)
            self._refreshing = True

        try:
            location = self.ensure_location()
            if location is None:
                return (False, 'Could not determine a location. Enter a city or "lat, lon".', None, None)

            snapshot = OpenMeteoClient.fetch_current(
                location.latitude,
                location.longitude,
                fetcher=self._fetcher,
                now_utc=self._utc_now(),
            )
            self._latest = snapshot
            return (True, None, location.label, snapshot)
        except Exception as exc:
            return (False, str(exc), None, self._latest)
        finally:
            with self._lock:
                self._refreshing = False

    def ensure_location(self) -> Optional[GeoLocation]:
        query = str(self.config.get("idle_tv_location_query", "") or "").strip()

        # 1) Direct "lat, lon" skips geocoding completely
        direct = OpenMeteoClient.try_parse_coordinates(query)
        if direct is not None:
            self._store_location(direct, query)
            return direct

        # 2) Reuse cached location if query matches and (for IP lookups) within 7 days
        cached = self._read_cached_location()
        if cached is not None:
            loc, resolved_for, resolved_at = cached
            if resolved_for == query:
                if query or (self._utc_now() - resolved_at <= self.IP_LOCATION_LIFETIME):
                    return loc

        # 3) Resolve via Open-Meteo geocoding or IP geolocation
        resolved = (
            OpenMeteoClient.geocode(query, fetcher=self._fetcher)
            if query
            else OpenMeteoClient.locate_by_ip(fetcher=self._fetcher)
        )
        if resolved is not None:
            self._store_location(resolved, query)
        return resolved

    def _read_cached_location(self) -> Optional[Tuple[GeoLocation, str, datetime]]:
        lat_raw = str(self.config.get("idle_tv_lat", "") or "").strip()
        lon_raw = str(self.config.get("idle_tv_lon", "") or "").strip()
        if not lat_raw or not lon_raw:
            return None
        try:
            lat = float(lat_raw)
            lon = float(lon_raw)
        except ValueError:
            return None

        resolved_for = str(self.config.get("idle_tv_resolved_for", "") or "")
        label = str(self.config.get("idle_tv_location_label", "") or "")
        ts = int(self.config.get("idle_tv_resolved_at_unix", 0) or 0)
        resolved_at = (
            datetime.fromtimestamp(ts, tz=timezone.utc)
            if ts > 0
            else datetime.min.replace(tzinfo=timezone.utc)
        )
        return (GeoLocation(lat, lon, label), resolved_for, resolved_at)

    def _store_location(self, location: GeoLocation, query: str) -> None:
        ts = int(self._utc_now().timestamp())
        updates = {
            "idle_tv_lat": f"{location.latitude:.4f}",
            "idle_tv_lon": f"{location.longitude:.4f}",
            "idle_tv_location_label": location.label or "",
            "idle_tv_resolved_for": query,
            "idle_tv_resolved_at_unix": ts,
        }
        if hasattr(self.config, "update_many"):
            self.config.update_many(updates)
        else:
            for k, v in updates.items():
                self.config.set(k, v)


class WeatherFetchWorker(QThread):
    """Runs IdleTvWeatherService.refresh() on a background thread."""

    finished_result = Signal(bool, str, str, object)

    def __init__(self, service: IdleTvWeatherService, parent=None):
        super().__init__(parent)
        self.service = service

    def run(self):
        ok, err, label, snapshot = self.service.refresh()
        self.finished_result.emit(ok, err or "", label or "", snapshot)


# ---------------------------------------------------------------------------
# Corner Panel State Builder
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IdleTvPanelState:
    visible: bool = False
    time_text: Optional[str] = None
    date_text: Optional[str] = None
    weather_text: Optional[str] = None
    weather_icon: Optional[str] = None
    is_day: bool = True
    align_right: bool = True
    scrim: bool = True
    shift_x: int = 0
    shift_y: int = 0


HIDDEN_PANEL_STATE = IdleTvPanelState(visible=False)


def format_idle_tv_time(now: datetime, fmt: Optional[str] = "auto") -> str:
    """Cross-platform 12/24-hour clock formatter (no platform-specific %-I/%#I flags)."""
    norm = (fmt or "auto").strip().lower()
    if norm == "24":
        use_24h = True
    elif norm == "12":
        use_24h = False
    else:
        loc = ""
        try:
            loc = (locale.getlocale()[0] or "").upper()
        except Exception:
            loc = ""
        if not loc:
            loc = (os.environ.get("LANG") or os.environ.get("LC_ALL") or "").upper()
        use_24h = not any(tag in loc for tag in ("_US", "-US"))

    if use_24h:
        return f"{now.hour:02d}:{now.minute:02d}"
    hour_12 = now.hour % 12 or 12
    ampm = "AM" if now.hour < 12 else "PM"
    return f"{hour_12}:{now.minute:02d} {ampm}"


def build_idle_tv_panel_state(
    config,
    weather: Optional[WeatherSnapshot] = None,
    now: Optional[datetime] = None,
) -> IdleTvPanelState:
    """Builds the immutable HUD state for the Idle TV corner panel."""
    if config is None or not config.get("idle_tv_mode", False):
        return HIDDEN_PANEL_STATE

    current_time = now or datetime.now()

    time_text = (
        format_idle_tv_time(current_time, config.get("idle_tv_clock_format", "auto"))
        if config.get("idle_tv_show_clock", True)
        else None
    )
    date_text = (
        f"{current_time.strftime('%A, %B')} {current_time.day}"
        if config.get("idle_tv_show_date", True)
        else None
    )

    weather_text = None
    icon = None
    if config.get("idle_tv_show_weather", True) and weather is not None:
        icon, description = OpenMeteoClient.describe(weather.weather_code)
        temp_str = OpenMeteoClient.format_temperature(
            weather.temperature_c,
            config.get("idle_tv_temp_unit", "auto"),
        )
        weather_text = f"{temp_str}  ·  {description}"

    if time_text is None and date_text is None and weather_text is None:
        return HIDDEN_PANEL_STATE

    # 3x3 pixel-shift grid advancing every 10 minutes for OLED burn-in protection
    step = ((current_time.hour * 60 + current_time.minute) // 10) % 9
    shift_x = (step % 3 - 1) * 6
    shift_y = (step // 3 - 1) * 6
    align_right = str(config.get("idle_tv_corner", "bottom_right")).strip().lower() != "bottom_left"

    return IdleTvPanelState(
        visible=True,
        time_text=time_text,
        date_text=date_text,
        weather_text=weather_text,
        weather_icon=icon,
        is_day=weather.is_day if weather is not None else True,
        align_right=align_right,
        scrim=bool(config.get("idle_tv_scrim", True)),
        shift_x=shift_x,
        shift_y=shift_y,
    )
