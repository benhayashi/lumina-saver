import random
from typing import Callable, Optional, Tuple
from PySide6.QtWidgets import QWidget, QLabel, QGraphicsOpacityEffect
from PySide6.QtCore import (
    Property,
    QPropertyAnimation,
    QSequentialAnimationGroup,
    QEasingCurve,
    QRect,
    QPoint,
    QParallelAnimationGroup,
    Qt,
)
from PySide6.QtGui import QColor, QPainter, QPixmap, QTransform


class FadeCurtainWidget(QWidget):
    """Hardware-lightweight click-through color curtain for Fade-to-Black transitions.

    Hidden automatically when fully transparent so it adds zero compositing overhead
    during video playback or idle display.
    """

    def __init__(self, parent: Optional[QWidget] = None, bg_color: str = "#000000"):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._color = QColor(bg_color) if QColor(bg_color).isValid() else QColor("#000000")
        self._opacity = 0.0
        self._active_group: Optional[QSequentialAnimationGroup] = None
        self.hide()

    def set_color(self, hex_color: str) -> None:
        c = QColor(hex_color)
        self._color = c if c.isValid() else QColor("#000000")
        if self.isVisible():
            self.update()

    def get_curtain_opacity(self) -> float:
        return self._opacity

    def set_curtain_opacity(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        self._opacity = clamped
        if clamped <= 0.001:
            self.hide()
        else:
            if not self.isVisible():
                self.show()
                self.raise_()
            self.update()

    curtain_opacity = Property(float, get_curtain_opacity, set_curtain_opacity)

    def paintEvent(self, event) -> None:
        if self._opacity <= 0.001:
            return
        painter = QPainter(self)
        c = QColor(self._color)
        c.setAlphaF(self._opacity)
        painter.fillRect(self.rect(), c)

    def cancel_transition(self) -> None:
        if self._active_group is not None:
            try:
                self._active_group.stop()
            except Exception:
                pass
            self._active_group = None


class TransitionManager:
    """Manages smooth Fade-to-Black, crossfade, and Ken Burns transitions."""

    @staticmethod
    def apply_fade_to_black(
        curtain: FadeCurtainWidget,
        swap_callback: Optional[Callable[[], None]] = None,
        duration_ms: int = 1200,
        on_complete: Optional[Callable[[], None]] = None,
    ) -> QSequentialAnimationGroup:
        """Dip-to-black transition: fade out -> swap media at peak black -> fade back in."""
        curtain.cancel_transition()
        total = max(100, int(duration_ms))
        half_out = max(50, total // 2)
        half_in = max(50, total - half_out)

        fade_out = QPropertyAnimation(curtain, b"curtain_opacity")
        fade_out.setDuration(half_out)
        fade_out.setStartValue(curtain.get_curtain_opacity())
        fade_out.setEndValue(1.0)
        fade_out.setEasingCurve(QEasingCurve.Type.InOutSine)

        fade_in = QPropertyAnimation(curtain, b"curtain_opacity")
        fade_in.setDuration(half_in)
        fade_in.setStartValue(1.0)
        fade_in.setEndValue(0.0)
        fade_in.setEasingCurve(QEasingCurve.Type.InOutSine)

        def _on_mid():
            if swap_callback:
                swap_callback()

        fade_out.finished.connect(_on_mid)

        group = QSequentialAnimationGroup(curtain)
        group.addAnimation(fade_out)
        group.addAnimation(fade_in)

        def _on_done():
            curtain._active_group = None
            curtain.set_curtain_opacity(0.0)
            if on_complete:
                on_complete()

        group.finished.connect(_on_done)
        curtain._active_group = group
        group.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        return group

    @staticmethod
    def apply_crossfade(old_widget: QWidget, new_widget: QWidget, duration_ms: int = 1000, on_complete=None):
        """Crossfades old_widget to new_widget with smooth opacity curves."""
        # Cancel any pending transition on old or new widgets
        for w in (old_widget, new_widget):
            if hasattr(w, "_current_transition") and w._current_transition:
                try:
                    w._current_transition.stop()
                except Exception:
                    pass
                w._current_transition = None

        old_effect = QGraphicsOpacityEffect(old_widget)
        new_effect = QGraphicsOpacityEffect(new_widget)

        old_widget.setGraphicsEffect(old_effect)
        new_widget.setGraphicsEffect(new_effect)

        new_widget.show()
        new_widget.raise_()

        anim_old = QPropertyAnimation(old_effect, b"opacity")
        anim_old.setDuration(duration_ms)
        anim_old.setStartValue(1.0)
        anim_old.setEndValue(0.0)
        anim_old.setEasingCurve(QEasingCurve.Type.InOutQuad)

        anim_new = QPropertyAnimation(new_effect, b"opacity")
        anim_new.setDuration(duration_ms)
        anim_new.setStartValue(0.0)
        anim_new.setEndValue(1.0)
        anim_new.setEasingCurve(QEasingCurve.Type.InOutQuad)

        group = QParallelAnimationGroup()
        group.addAnimation(anim_old)
        group.addAnimation(anim_new)

        def cleanup():
            old_widget.hide()
            old_widget.setGraphicsEffect(None)
            new_widget.setGraphicsEffect(None)
            new_widget._current_transition = None
            if on_complete:
                on_complete()

        group.finished.connect(cleanup)
        group.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        new_widget._current_transition = group

    @staticmethod
    def calculate_kenburns_transform(pixmap_size: QPoint, container_size: QPoint, progress: float) -> Tuple[QRect, QRect]:
        """Calculates start and end rectangles for smooth Ken Burns pan/zoom."""
        sw, sh = pixmap_size.x(), pixmap_size.y()
        cw, ch = container_size.x(), container_size.y()

        if sw == 0 or sh == 0 or cw == 0 or ch == 0:
            return QRect(0, 0, cw, ch), QRect(0, 0, cw, ch)

        scale_base = max(cw / sw, ch / sh)
        zoom_start = scale_base * random.uniform(1.0, 1.05)
        zoom_end = scale_base * random.uniform(1.08, 1.15)

        dx = (sw * zoom_end - cw) / 2
        dy = (sh * zoom_end - ch) / 2

        # Random pan directions
        pan_x = random.choice([-dx, dx])
        pan_y = random.choice([-dy, dy])

        rect_start = QRect(int(-dx), int(-dy), int(sw * zoom_start), int(sh * zoom_start))
        rect_end = QRect(int(pan_x), int(pan_y), int(sw * zoom_end), int(sh * zoom_end))

        return rect_start, rect_end
