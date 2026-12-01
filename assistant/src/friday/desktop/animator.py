"""Pure-Python character state machine, pose blending, and animation math (zero Qt imports)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
import math
import random

from friday.desktop.character.poses import (
    POSES,
    Pose,
    blend_pose,
    ease_in_out_cubic,
    pose_for_state,
    pose_with_overrides,
)


class CharacterState(str, Enum):
    """Supported animation states for the floating Friday character."""

    IDLE = "idle"
    HOVER = "hover"
    WAVE = "wave"
    GREETING = "greeting"
    GOODBYE = "goodbye"
    LISTENING = "listening"
    THINKING = "thinking"
    SEARCHING = "searching"
    TALKING = "talking"
    HAPPY = "happy"
    VERY_HAPPY = "very_happy"
    APOLOGETIC = "apologetic"
    CURIOUS = "curious"
    CONFUSED = "confused"
    THANKS = "thanks"
    DRAG = "drag"
    ERROR = "error"
    SLEEPING = "sleeping"
    TIRED = "tired"
    REMINDER_WATER = "water"
    REMINDER_STRETCH = "stretch"
    REMINDER_EYES = "eyes"
    REMINDER_POSTURE = "posture"
    REMINDER_WALK = "walk"
    REMINDER_WIND_DOWN = "wind_down"


_TRANSIENT_STATES = frozenset(
    {
        CharacterState.HAPPY,
        CharacterState.VERY_HAPPY,
        CharacterState.APOLOGETIC,
        CharacterState.CURIOUS,
        CharacterState.THANKS,
        CharacterState.WAVE,
        CharacterState.GREETING,
        CharacterState.GOODBYE,
        CharacterState.REMINDER_WATER,
        CharacterState.REMINDER_STRETCH,
        CharacterState.REMINDER_EYES,
        CharacterState.REMINDER_POSTURE,
        CharacterState.REMINDER_WALK,
        CharacterState.REMINDER_WIND_DOWN,
    }
)


@dataclass(frozen=True, slots=True)
class CharacterPose:
    """Normalized visual parameters consumed by CharacterWidget.paintEvent."""

    state: CharacterState
    pose: Pose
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
    shake_x: float = 0.0           # horizontal shake offset
    wave_angle: float = 0.0        # radians for HOVER/WAVE gesture
    z_float: float = 0.0           # 0.0 .. 1.0 for SLEEPING "z"


class CharacterAnimator:
    """Deterministic state machine with 150-250ms eased pose transitions and 30 FPS clock control.

    During IDLE, TIRED, and SLEEPING, ``needs_animation_timer()`` returns False so
    zero continuous frame timers run; only single-shot blink, glance, and sleep timers fire.
    """

    def __init__(
        self,
        *,
        sleep_after_seconds: float = 120.0,
        happy_duration: float = 1.5,
        wave_duration: float = 2.0,
        reminder_duration: float = 2.4,
        error_shake_duration: float = 0.55,
        blink_duration: float = 0.14,
        glance_duration: float = 0.85,
        transition_duration: float = 0.20,
        reduce_motion: bool = False,
        expressions_enabled: bool = True,
        hands_enabled: bool = True,
        cursor_follow: bool = True,
        gesture_while_talking: bool = True,
        mouth_sync: bool = True,
        rng: random.Random | None = None,
    ) -> None:
        self.sleep_after_seconds = max(10.0, float(sleep_after_seconds))
        self.happy_duration = max(0.2, float(happy_duration))
        self.wave_duration = max(0.2, float(wave_duration))
        self.reminder_duration = max(0.4, float(reminder_duration))
        self.error_shake_duration = max(0.1, float(error_shake_duration))
        self.blink_duration = max(0.05, float(blink_duration))
        self.glance_duration = max(0.2, float(glance_duration))
        self.transition_duration = max(0.05, min(0.35, float(transition_duration)))

        self.reduce_motion = bool(reduce_motion)
        self.expressions_enabled = bool(expressions_enabled)
        self.hands_enabled = bool(hands_enabled)
        self.cursor_follow = bool(cursor_follow)
        self.gesture_while_talking = bool(gesture_while_talking)
        self.mouth_sync = bool(mouth_sync)
        self._rng = rng or random.Random()

        self.state: CharacterState = CharacterState.IDLE
        self.error_message: str = ""
        self.paused: bool = False
        self.is_blinking: bool = False
        self.is_glancing: bool = False

        self._elapsed_in_state: float = 0.0
        self._phase: float = 0.0
        self._talk_energy: float = 0.0
        self._talk_token_count: int = 0
        self._talk_gesture_idx: int = 0
        self._mouth_toggle: bool = False

        self._look_x: float = 0.0
        self._look_y: float = 0.0
        self._glance_x: float = 0.0
        self._glance_y: float = 0.0

        self._pose_override_name: str | None = None
        self._from_pose: Pose = POSES["neutral"]
        self._transition_elapsed: float = self.transition_duration

    def _base_target_pose(self) -> Pose:
        if self._pose_override_name and self._pose_override_name in POSES:
            return POSES[self._pose_override_name]
        return pose_for_state(self.state)

    def _current_state_duration(self) -> float | None:
        if self.state in {CharacterState.WAVE, CharacterState.GREETING, CharacterState.GOODBYE}:
            return self.wave_duration
        if self.state in {
            CharacterState.HAPPY,
            CharacterState.VERY_HAPPY,
            CharacterState.APOLOGETIC,
            CharacterState.CURIOUS,
            CharacterState.THANKS,
        }:
            return self.happy_duration
        if self.state in {
            CharacterState.REMINDER_WATER,
            CharacterState.REMINDER_STRETCH,
            CharacterState.REMINDER_EYES,
            CharacterState.REMINDER_POSTURE,
            CharacterState.REMINDER_WALK,
            CharacterState.REMINDER_WIND_DOWN,
        }:
            return self.reminder_duration
        return None

    def transition_to(
        self,
        new_state: CharacterState,
        *,
        error_message: str = "",
        pose_name: str | None = None,
    ) -> bool:
        """Transition cleanly to ``new_state`` (and optional named ``pose_name``)."""
        prev_pose = self._current_blended_pose()
        changed = (
            (self.state != new_state)
            or (pose_name != self._pose_override_name)
            or (new_state == CharacterState.ERROR and error_message != self.error_message)
        )

        self.state = new_state
        self._pose_override_name = pose_name
        self._elapsed_in_state = 0.0
        self._from_pose = prev_pose
        self._transition_elapsed = self.transition_duration if self.reduce_motion else 0.0

        if new_state == CharacterState.ERROR:
            self.error_message = error_message or "Something went wrong."
            self.is_blinking = False
        else:
            if new_state != CharacterState.IDLE:
                self.error_message = ""
            if new_state in {CharacterState.SLEEPING, CharacterState.REMINDER_EYES}:
                self.is_blinking = False

        if new_state == CharacterState.TALKING:
            self._talk_energy = 1.0
        return changed

    def on_token(self, token_text: str = "") -> None:
        """Update mouth sync and sentence-break gestures as streamed tokens arrive."""
        if self.state != CharacterState.TALKING:
            self.transition_to(CharacterState.TALKING)
        self._talk_energy = 1.0
        self._talk_token_count += 1
        if self._talk_token_count % 2 == 1:
            self._mouth_toggle = not self._mouth_toggle
        if token_text and any(ch in token_text for ch in (".", "!", "?", "\n")):
            self._talk_gesture_idx = (self._talk_gesture_idx + 1) % 3

    def set_cursor_offset(self, nx: float, ny: float) -> None:
        """Set normalized cursor look direction clamped to [-1.0, 1.0]."""
        if not self.cursor_follow:
            return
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
        if self.state in {CharacterState.SLEEPING, CharacterState.ERROR, CharacterState.REMINDER_EYES}:
            return False
        self.is_blinking = True
        return True

    def end_blink(self) -> bool:
        """End an active blink."""
        if not self.is_blinking:
            return False
        self.is_blinking = False
        return True

    def next_glance_delay_seconds(self) -> float:
        """Return random delay in [8.0, 15.0] seconds until the next idle glance."""
        return self._rng.uniform(8.0, 15.0)

    def start_glance(self) -> bool:
        """Start a brief natural random glance during idle."""
        if self.paused or self.reduce_motion or self.state != CharacterState.IDLE:
            return False
        self._glance_x = self._rng.uniform(-0.55, 0.55)
        self._glance_y = self._rng.uniform(-0.30, 0.25)
        self.is_glancing = True
        return True

    def end_glance(self) -> bool:
        """Return pupils smoothly back to center after glance."""
        if not self.is_glancing:
            return False
        self.is_glancing = False
        self._glance_x = 0.0
        self._glance_y = 0.0
        return True

    def set_paused(self, paused: bool) -> None:
        """Pause or resume animations (e.g. when hidden or screen locked)."""
        self.paused = paused

    def needs_animation_timer(self) -> bool:
        """Return True only when the 30 FPS animation clock should run."""
        if self.paused or self.reduce_motion:
            return False
        if self.state in {CharacterState.IDLE, CharacterState.SLEEPING, CharacterState.TIRED}:
            return False
        if self.state == CharacterState.ERROR:
            return self._elapsed_in_state < self.error_shake_duration or (
                self._transition_elapsed < self.transition_duration
            )
        return True

    def tick(self, dt: float) -> bool:
        """Advance active animation and pose transition by ``dt`` seconds.

        Returns True if the 30 FPS animation timer should continue running.
        """
        if self.paused:
            return False
        dt_clamped = max(0.0, float(dt))
        self._elapsed_in_state += dt_clamped
        self._phase += dt_clamped
        if self._transition_elapsed < self.transition_duration:
            self._transition_elapsed = min(self.transition_duration, self._transition_elapsed + dt_clamped)

        duration = self._current_state_duration()
        if duration is not None and self._elapsed_in_state >= duration:
            self._pose_override_name = None
            self.state = CharacterState.IDLE
            self._elapsed_in_state = 0.0
            # Complete immediately to idle without spinning a background timer
            self._transition_elapsed = self.transition_duration
            return False

        if self.state == CharacterState.TALKING:
            self._talk_energy = max(0.25, self._talk_energy - dt_clamped * 1.4)

        return self.needs_animation_timer()

    def _current_blended_pose(self) -> Pose:
        target = self._base_target_pose()
        if self._transition_elapsed >= self.transition_duration or self.reduce_motion:
            return target
        t = ease_in_out_cubic(self._transition_elapsed / self.transition_duration)
        return blend_pose(self._from_pose, target, t)

    def _apply_motion_modifiers(self, base: Pose) -> tuple[Pose, float, float, float, float, float, float, float, float, float]:
        """Apply procedural micro-motion and per-state gestures without creating timers."""
        face = base.face
        lh = base.left_hand
        rh = base.right_hand
        bx = base.body_offset_x
        by = base.body_offset_y
        tilt = base.body_tilt

        glow = 0.44
        orbit = 0.0
        scan = 0.0
        talk_pulse = 0.0
        sparkle = 0.0
        shake_x = 0.0
        wave_rad = 0.0

        look_x = face.pupil_x
        look_y = face.pupil_y
        eye_open = face.eye_open

        if self.state == CharacterState.IDLE:
            if self.is_glancing:
                look_x = self._glance_x
                look_y = self._glance_y
        elif self.state == CharacterState.HOVER:
            glow = 0.68
            if self.cursor_follow:
                look_x = self._look_x
                look_y = self._look_y
            wave_rad = math.sin(self._phase * 7.5) * 0.45
            by += math.sin(self._phase * 2.5) * 0.03
            rh = replace(rh, rotation=rh.rotation + math.degrees(wave_rad) * 0.45)
        elif self.state in {CharacterState.WAVE, CharacterState.GREETING, CharacterState.GOODBYE}:
            glow = 0.78
            wave_rad = math.sin(self._phase * 9.5) * 0.65
            by += math.sin(self._phase * 4.5) * 0.04
            deg = math.degrees(wave_rad) * 0.65
            rh = replace(rh, hand_y=rh.hand_y + math.sin(self._phase * 9.5) * 0.07, rotation=rh.rotation + deg)
            if base.name == "greeting_return":
                lh = replace(lh, hand_y=lh.hand_y - math.sin(self._phase * 9.5) * 0.07, rotation=lh.rotation - deg)
        elif self.state == CharacterState.LISTENING:
            glow = 0.72 + 0.10 * math.sin(self._phase * 4.0)
            bx = 0.05
            # Hands "type" gently while user types in chat panel
            left_tap = math.sin(self._phase * 15.0) * 0.08
            right_tap = math.cos(self._phase * 15.0) * 0.08
            lh = replace(lh, hand_y=lh.hand_y + left_tap, rotation=lh.rotation + left_tap * 80.0)
            rh = replace(rh, hand_y=rh.hand_y + right_tap, rotation=rh.rotation - right_tap * 80.0)
        elif self.state == CharacterState.THINKING:
            glow = 0.55 + 0.30 * (0.5 + 0.5 * math.sin(self._phase * 4.2))
            orbit = (self._phase * 3.2) % (2.0 * math.pi)
            by += math.sin(self._phase * 3.0) * 0.04
        elif self.state == CharacterState.SEARCHING:
            glow = 0.75
            scan = 0.5 + 0.5 * math.sin(self._phase * 4.5)
            look_x = (scan - 0.5) * 0.85
            rh = replace(
                rh,
                hand_x=0.72 + (scan - 0.5) * 0.45,
                hand_y=0.05 + math.cos(self._phase * 4.5) * 0.08,
            )
        elif self.state == CharacterState.TALKING:
            talk_pulse = self._talk_energy * (0.5 + 0.5 * math.sin(self._phase * 14.0))
            glow = 0.60 + 0.28 * talk_pulse
            by += math.sin(self._phase * 5.0) * 0.025
            if self.mouth_sync:
                m_open = 0.18 + 0.58 * self._talk_energy * (0.85 if self._mouth_toggle else 0.35)
                face = replace(face, mouth_open=min(1.0, m_open))
            if self.gesture_while_talking:
                gest = math.sin(self._phase * 6.0)
                if self._talk_gesture_idx == 0:
                    rh = replace(rh, finger_pose="open", hand_y=-0.04 + gest * 0.08, rotation=-22.0 + gest * 14.0)
                elif self._talk_gesture_idx == 1:
                    lh = replace(lh, finger_pose="point", hand_y=-0.06 - gest * 0.08, rotation=24.0 - gest * 12.0)
                else:
                    lh = replace(lh, finger_pose="open", hand_y=0.04 + gest * 0.06, rotation=-35.0)
                    rh = replace(rh, finger_pose="open", hand_y=0.04 - gest * 0.06, rotation=35.0)
        elif self.state in {CharacterState.HAPPY, CharacterState.VERY_HAPPY, CharacterState.THANKS}:
            progress = min(1.0, self._elapsed_in_state / self.happy_duration)
            sparkle = math.sin(progress * math.pi)
            glow = 0.85
            by -= 0.05 * sparkle
            if self.state == CharacterState.HAPPY:
                # Subtle double-clap / cheer pulse
                clap = abs(math.sin(self._phase * 11.0)) * 0.10
                rh = replace(rh, hand_y=rh.hand_y - clap)
        elif self.state == CharacterState.ERROR:
            glow = 0.80
            if self._elapsed_in_state < self.error_shake_duration:
                decay = 1.0 - (self._elapsed_in_state / self.error_shake_duration)
                shake_x = math.sin(self._phase * 42.0) * decay
            else:
                # Settle into small shrug after hands-to-head shock
                lh = replace(lh, hand_y=0.08, rotation=-55.0)
                rh = replace(rh, hand_y=0.08, rotation=55.0)
        elif self.state == CharacterState.SLEEPING:
            glow = 0.22
            eye_open = 0.0
        elif self.state == CharacterState.REMINDER_WATER:
            glow = 0.78
            # Cheers lift toward mouth
            lift = 0.5 + 0.5 * math.sin(self._phase * 5.0)
            lh = replace(lh, hand_x=-0.72 + lift * 0.10, hand_y=-0.05 - lift * 0.18)
        elif self.state == CharacterState.REMINDER_STRETCH:
            glow = 0.78
            if self._elapsed_in_state < self.reminder_duration * 0.5:
                # Reach up
                lh = replace(lh, hand_x=-0.92, hand_y=-0.72, rotation=16.0)
                rh = replace(rh, hand_x=0.92, hand_y=-0.72, rotation=-16.0)
            else:
                # Stretch wide to the sides
                lh = replace(lh, hand_x=-1.32, hand_y=-0.05, rotation=75.0)
                rh = replace(rh, hand_x=1.32, hand_y=-0.05, rotation=-75.0)
        elif self.state == CharacterState.REMINDER_EYES:
            glow = 0.58
            if self._elapsed_in_state > self.reminder_duration * 0.65:
                # Gently open eyes and lower hands near completion
                eye_open = 1.0
                lh = replace(lh, hand_x=-0.96, hand_y=0.32)
                rh = replace(rh, hand_x=0.96, hand_y=0.32)
        elif self.state == CharacterState.REMINDER_WALK:
            glow = 0.76
            swing = math.sin(self._phase * 8.0) * 0.22
            lh = replace(lh, hand_y=0.22 + swing, rotation=swing * 80.0)
            rh = replace(rh, hand_y=0.22 - swing, rotation=-swing * 80.0)
            by += abs(math.sin(self._phase * 8.0)) * -0.05

        if self.is_blinking:
            eye_open = 0.08

        if not self.expressions_enabled:
            face = replace(
                POSES["neutral"].face,
                eye_open=eye_open,
                pupil_x=look_x,
                pupil_y=look_y,
            )
        else:
            face = replace(
                face,
                eye_open=max(0.0, min(1.0, eye_open)),
                pupil_x=max(-1.0, min(1.0, look_x)),
                pupil_y=max(-1.0, min(1.0, look_y)),
            )

        if not self.hands_enabled:
            lh = replace(lh, visible=False, held_item="")
            rh = replace(rh, visible=False, held_item="")

        final_pose = replace(
            base,
            face=face,
            left_hand=lh,
            right_hand=rh,
            body_offset_x=bx,
            body_offset_y=by,
            body_tilt=tilt,
        )
        return final_pose, glow, orbit, scan, talk_pulse, sparkle, shake_x, wave_rad, look_x, look_y

    def compute_pose(self) -> CharacterPose:
        """Compute current normalized rendering pose for CharacterWidget."""
        if self.reduce_motion:
            return self._compute_reduced_motion_pose()

        blended = self._current_blended_pose()
        (
            final_pose,
            glow,
            orbit,
            scan,
            talk_pulse,
            sparkle,
            shake_x,
            wave_rad,
            look_x,
            look_y,
        ) = self._apply_motion_modifiers(blended)

        return CharacterPose(
            state=self.state,
            pose=final_pose,
            eye_openness=final_pose.face.eye_open,
            eye_scale=1.18 if final_pose.face.eye_shape == "wide" else 1.0,
            look_x=look_x,
            look_y=look_y,
            lean_x=final_pose.body_offset_x,
            bob_y=final_pose.body_offset_y,
            glow_intensity=glow,
            orbit_angle=orbit,
            scan_progress=scan,
            talk_pulse=talk_pulse,
            sparkle_alpha=sparkle,
            shake_x=shake_x,
            wave_angle=wave_rad,
            z_float=0.5 if self.state == CharacterState.SLEEPING else 0.0,
        )

    def _compute_reduced_motion_pose(self) -> CharacterPose:
        base = self._base_target_pose()
        face = base.face
        lh = base.left_hand
        rh = base.right_hand
        if not self.expressions_enabled:
            face = POSES["neutral"].face
        if not self.hands_enabled:
            lh = replace(lh, visible=False, held_item="")
            rh = replace(rh, visible=False, held_item="")
        static_pose = replace(base, face=face, left_hand=lh, right_hand=rh)
        return CharacterPose(
            state=self.state,
            pose=static_pose,
            eye_openness=0.0 if self.state == CharacterState.SLEEPING else static_pose.face.eye_open,
            eye_scale=1.15 if self.state == CharacterState.LISTENING else 1.0,
            glow_intensity=0.25 if self.state == CharacterState.SLEEPING else 0.65,
            sparkle_alpha=0.8 if self.state == CharacterState.HAPPY else 0.0,
            talk_pulse=0.6 if self.state == CharacterState.TALKING else 0.0,
            scan_progress=0.5 if self.state == CharacterState.SEARCHING else 0.0,
            z_float=0.5 if self.state == CharacterState.SLEEPING else 0.0,
        )
