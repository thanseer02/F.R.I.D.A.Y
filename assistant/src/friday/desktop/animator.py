"""Pure-Python character state machine and animation math (zero Qt imports)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import random


class CharacterState(str, Enum):
    """Supported animation states for the floating Friday character."""

    IDLE = "idle"
    HOVER = "hover"
    WAVE = "wave"
    LISTENING = "listening"
    THINKING = "thinking"
    SEARCHING = "searching"
    TALKING = "talking"
    HAPPY = "happy"
    ERROR = "error"
    SLEEPING = "sleeping"


@dataclass(frozen=True, slots=True)
class CharacterPose:
    """Normalized visual parameters consumed by CharacterWidget.paintEvent."""

    state: CharacterState
    eye_openness: float = 1.0      # 0.0 (closed/blink) .. 1.0 (open)
    eye_scale: float = 1.0         # > 1.0 when listening/alert
    look_x: float = 0.0            # -1.0 .. 1.0
    look_y: float = 0.0            # -1.0 .. 1.0
    lean_x: float = 0.0            # horizontal lean offset in normalized units
    bob_y: float = 0.0             # vertical float offset in normalized units
    glow_intensity: float = 0.45   # 0.0 .. 1.0
    orbit_angle: float = 0.0       # radians for THINKING orbiting dots
    scan_progress: float = 0.0     # 0.0 .. 1.0 for SEARCHING magnifier sweep
    talk_pulse: float = 0.0        # 0.0 .. 1.0 for TALKING mouth/glow pulse
    sparkle_alpha: float = 0.0     # 0.0 .. 1.0 for HAPPY sparkles
    shake_x: float = 0.0           # horizontal shake offset in pixels-equivalent
    wave_angle: float = 0.0        # radians for HOVER small wave
    z_float: float = 0.0           # 0.0 .. 1.0 for SLEEPING "z"


class CharacterAnimator:
    """Deterministic state machine and 30 FPS animation clock controller.

    During IDLE and SLEEPING, ``needs_animation_timer()`` is False so zero
    continuous frame timers run; only single-shot blink and sleep timers fire.
    """

    def __init__(
        self,
        *,
        sleep_after_seconds: float = 120.0,
        happy_duration: float = 1.0,
        wave_duration: float = 1.4,
        error_shake_duration: float = 0.55,
        blink_duration: float = 0.14,
        reduce_motion: bool = False,
        rng: random.Random | None = None,
    ) -> None:
        self.sleep_after_seconds = max(10.0, float(sleep_after_seconds))
        self.happy_duration = max(0.2, float(happy_duration))
        self.wave_duration = max(0.2, float(wave_duration))
        self.error_shake_duration = max(0.1, float(error_shake_duration))
        self.blink_duration = max(0.05, float(blink_duration))
        self.reduce_motion = reduce_motion
        self._rng = rng or random.Random()

        self.state: CharacterState = CharacterState.IDLE
        self.error_message: str = ""
        self.paused: bool = False
        self.is_blinking: bool = False

        self._elapsed_in_state: float = 0.0
        self._phase: float = 0.0
        self._talk_energy: float = 0.0
        self._look_x: float = 0.0
        self._look_y: float = 0.0

    def transition_to(
        self,
        new_state: CharacterState,
        *,
        error_message: str = "",
    ) -> bool:
        """Transition to ``new_state``. Returns True if state or message changed."""
        changed = (self.state != new_state) or (
            new_state == CharacterState.ERROR and error_message != self.error_message
        )
        self.state = new_state
        self._elapsed_in_state = 0.0
        if new_state == CharacterState.ERROR:
            self.error_message = error_message or "Something went wrong."
            self.is_blinking = False
        else:
            if new_state != CharacterState.IDLE:
                self.error_message = ""
            if new_state == CharacterState.SLEEPING:
                self.is_blinking = False
        if new_state == CharacterState.TALKING:
            self._talk_energy = 1.0
        return changed

    def on_token(self) -> None:
        """Boost talking pulse when a streamed token arrives."""
        if self.state != CharacterState.TALKING:
            self.transition_to(CharacterState.TALKING)
        self._talk_energy = 1.0

    def set_cursor_offset(self, nx: float, ny: float) -> None:
        """Set normalized cursor look direction clamped to [-1.0, 1.0]."""
        self._look_x = max(-1.0, min(1.0, float(nx)))
        self._look_y = max(-1.0, min(1.0, float(ny)))

    def clear_cursor_offset(self) -> None:
        """Reset eye look direction to center."""
        self._look_x = 0.0
        self._look_y = 0.0

    def next_blink_delay_seconds(self) -> float:
        """Return random delay in [3.0, 6.0] seconds until the next blink."""
        return self._rng.uniform(3.0, 6.0)

    def start_blink(self) -> bool:
        """Trigger a blink if awake; returns True if visual pose changed."""
        if self.paused or self.reduce_motion:
            return False
        if self.state not in {CharacterState.IDLE, CharacterState.HOVER, CharacterState.LISTENING}:
            return False
        self.is_blinking = True
        return True

    def end_blink(self) -> bool:
        """End an active blink."""
        if not self.is_blinking:
            return False
        self.is_blinking = False
        return True

    def set_paused(self, paused: bool) -> None:
        """Pause or resume animations (e.g. when hidden or screen locked)."""
        self.paused = paused

    def needs_animation_timer(self) -> bool:
        """Return True only when the 30 FPS animation clock should be active."""
        if self.paused or self.reduce_motion:
            return False
        if self.state in {CharacterState.IDLE, CharacterState.SLEEPING}:
            return False
        if self.state == CharacterState.ERROR:
            return self._elapsed_in_state < self.error_shake_duration
        return True

    def tick(self, dt: float) -> bool:
        """Advance active animation by ``dt`` seconds.

        Returns True if the 30 FPS animation timer should continue running.
        """
        if self.paused:
            return False
        dt_clamped = max(0.0, float(dt))
        self._elapsed_in_state += dt_clamped
        self._phase += dt_clamped

        if self.state == CharacterState.HAPPY and self._elapsed_in_state >= self.happy_duration:
            self.transition_to(CharacterState.IDLE)
            return False

        if self.state == CharacterState.WAVE and self._elapsed_in_state >= self.wave_duration:
            self.transition_to(CharacterState.IDLE)
            return False

        if self.state == CharacterState.TALKING:
            self._talk_energy = max(0.25, self._talk_energy - dt_clamped * 1.4)

        return self.needs_animation_timer()

    def compute_pose(self) -> CharacterPose:
        """Compute current normalized rendering pose for the character."""
        if self.reduce_motion:
            return self._compute_reduced_motion_pose()

        eye_open = 0.08 if self.is_blinking else 1.0
        eye_scale = 1.0
        look_x = 0.0
        look_y = 0.0
        lean_x = 0.0
        bob_y = 0.0
        glow = 0.42
        orbit = 0.0
        scan = 0.0
        talk_pulse = 0.0
        sparkle = 0.0
        shake_x = 0.0
        wave = 0.0
        z_float = 0.0

        if self.state == CharacterState.HOVER:
            look_x = self._look_x
            look_y = self._look_y
            glow = 0.68
            wave = math.sin(self._phase * 7.5) * 0.45
            bob_y = math.sin(self._phase * 2.5) * 0.04
        elif self.state == CharacterState.WAVE:
            glow = 0.78
            wave = math.sin(self._phase * 10.0) * 0.65
            bob_y = math.sin(self._phase * 4.5) * 0.06
        elif self.state == CharacterState.LISTENING:
            eye_scale = 1.18
            lean_x = 0.08
            look_x = 0.25
            glow = 0.72 + 0.1 * math.sin(self._phase * 4.0)
        elif self.state == CharacterState.THINKING:
            glow = 0.55 + 0.35 * (0.5 + 0.5 * math.sin(self._phase * 4.2))
            orbit = (self._phase * 3.2) % (2.0 * math.pi)
            bob_y = math.sin(self._phase * 3.0) * 0.05
        elif self.state == CharacterState.SEARCHING:
            glow = 0.75
            scan = 0.5 + 0.5 * math.sin(self._phase * 4.5)
            look_x = (scan - 0.5) * 0.9
        elif self.state == CharacterState.TALKING:
            talk_pulse = self._talk_energy * (0.5 + 0.5 * math.sin(self._phase * 14.0))
            glow = 0.6 + 0.3 * talk_pulse
            bob_y = math.sin(self._phase * 5.0) * 0.03
        elif self.state == CharacterState.HAPPY:
            progress = min(1.0, self._elapsed_in_state / self.happy_duration)
            sparkle = math.sin(progress * math.pi)
            glow = 0.85
            bob_y = -0.08 * sparkle
        elif self.state == CharacterState.ERROR:
            glow = 0.8
            if self._elapsed_in_state < self.error_shake_duration:
                decay = 1.0 - (self._elapsed_in_state / self.error_shake_duration)
                shake_x = math.sin(self._phase * 42.0) * decay
        elif self.state == CharacterState.SLEEPING:
            eye_open = 0.0
            glow = 0.2
            z_float = 0.5

        return CharacterPose(
            state=self.state,
            eye_openness=eye_open,
            eye_scale=eye_scale,
            look_x=look_x,
            look_y=look_y,
            lean_x=lean_x,
            bob_y=bob_y,
            glow_intensity=glow,
            orbit_angle=orbit,
            scan_progress=scan,
            talk_pulse=talk_pulse,
            sparkle_alpha=sparkle,
            shake_x=shake_x,
            wave_angle=wave,
            z_float=z_float,
        )

    def _compute_reduced_motion_pose(self) -> CharacterPose:
        return CharacterPose(
            state=self.state,
            eye_openness=0.0 if self.state == CharacterState.SLEEPING else 1.0,
            eye_scale=1.15 if self.state == CharacterState.LISTENING else 1.0,
            glow_intensity=0.25 if self.state == CharacterState.SLEEPING else 0.65,
            sparkle_alpha=0.8 if self.state == CharacterState.HAPPY else 0.0,
            talk_pulse=0.6 if self.state == CharacterState.TALKING else 0.0,
            scan_progress=0.5 if self.state == CharacterState.SEARCHING else 0.0,
        )
