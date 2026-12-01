"""Named expressive poses, smooth pose blending, state mapping, and emotion cues."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re

from friday.desktop.character.face import FaceParams, blend_face_params
from friday.desktop.character.hands import HandParams, blend_hand_params


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def ease_in_out_cubic(t: float) -> float:
    """Smooth cubic ease in/out for t in [0.0, 1.0]."""
    u = _clamp(t, 0.0, 1.0)
    if u < 0.5:
        return 4.0 * u * u * u
    return 1.0 - ((-2.0 * u + 2.0) ** 3) / 2.0


@dataclass(frozen=True, slots=True)
class Pose:
    """Complete expressive pose combining face, left/right hands, body offset/tilt, and prop."""

    name: str
    face: FaceParams
    left_hand: HandParams
    right_hand: HandParams
    body_offset_x: float = 0.0
    body_offset_y: float = 0.0
    body_tilt: float = 0.0
    floating_prop: str = ""


def _left_rest(*, hy: float = 0.34, pose: str = "open", rot: float = 12.0, held: str = "") -> HandParams:
    return HandParams(
        shoulder_x=-0.88,
        shoulder_y=0.22,
        hand_x=-1.04,
        hand_y=hy,
        finger_pose=pose,
        rotation=rot,
        held_item=held,
    )


def _right_rest(*, hy: float = 0.34, pose: str = "open", rot: float = -12.0, held: str = "") -> HandParams:
    return HandParams(
        shoulder_x=0.88,
        shoulder_y=0.22,
        hand_x=1.04,
        hand_y=hy,
        finger_pose=pose,
        rotation=rot,
        held_item=held,
    )


def blend_pose(a: Pose, b: Pose, t: float) -> Pose:
    """Interpolate cleanly between two poses (clamping t to [0.0, 1.0])."""
    u = _clamp(t, 0.0, 1.0)
    if u <= 0.0:
        return a
    if u >= 1.0:
        return b
    return Pose(
        name=b.name if u >= 0.5 else a.name,
        face=blend_face_params(a.face, b.face, u),
        left_hand=blend_hand_params(a.left_hand, b.left_hand, u),
        right_hand=blend_hand_params(a.right_hand, b.right_hand, u),
        body_offset_x=_clamp(a.body_offset_x + (b.body_offset_x - a.body_offset_x) * u, -0.5, 0.5),
        body_offset_y=_clamp(a.body_offset_y + (b.body_offset_y - a.body_offset_y) * u, -0.5, 0.5),
        body_tilt=_clamp(a.body_tilt + (b.body_tilt - a.body_tilt) * u, -25.0, 25.0),
        floating_prop=b.floating_prop if u >= 0.5 else a.floating_prop,
    )


POSES: dict[str, Pose] = {
    "neutral": Pose(
        name="neutral",
        face=FaceParams(eye_open=1.0, eye_shape="round", mouth_curve=0.22),
        left_hand=_left_rest(),
        right_hand=_right_rest(),
    ),
    "happy": Pose(
        name="happy",
        face=FaceParams(
            eye_open=0.95,
            eye_shape="happy_arc",
            brow_height=0.25,
            mouth_curve=0.72,
            cheek_blush=0.45,
        ),
        left_hand=_left_rest(hy=0.24, pose="open", rot=18.0),
        right_hand=HandParams(0.88, 0.22, 1.08, -0.05, "point", -8.0),
        body_offset_y=-0.04,
        floating_prop="checkmark",
    ),
    "very_happy": Pose(
        name="very_happy",
        face=FaceParams(
            eye_open=0.65,
            eye_shape="happy_arc",
            brow_height=0.35,
            mouth_curve=0.95,
            mouth_open=0.55,
            cheek_blush=0.65,
        ),
        left_hand=HandParams(-0.88, 0.20, -1.08, -0.22, "open", 24.0),
        right_hand=HandParams(0.88, 0.20, 1.08, -0.22, "open", -24.0),
        body_offset_y=-0.06,
        floating_prop="sparkle",
    ),
    "excited": Pose(
        name="excited",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="wide",
            brow_height=0.55,
            mouth_curve=0.85,
            mouth_open=0.62,
            cheek_blush=0.5,
        ),
        left_hand=HandParams(-0.88, 0.14, -1.06, -0.45, "open", 20.0),
        right_hand=HandParams(0.88, 0.14, 1.06, -0.45, "open", -20.0),
        body_offset_y=-0.08,
        floating_prop="sparkle",
    ),
    "curious": Pose(
        name="curious",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="round",
            pupil_x=0.25,
            pupil_y=-0.15,
            brow_angle_left=8.0,
            brow_angle_right=-14.0,
            brow_height=0.35,
            mouth_curve=0.12,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.85, 0.24, 0.62, 0.50, "point", -18.0),
        body_tilt=7.0,
        floating_prop="question_mark",
    ),
    "thinking": Pose(
        name="thinking",
        face=FaceParams(
            eye_open=0.88,
            eye_shape="round",
            pupil_x=0.45,
            pupil_y=-0.42,
            brow_angle_left=14.0,
            brow_angle_right=10.0,
            brow_height=-0.15,
            mouth_curve=0.0,
        ),
        # Right hand on chin, left hand tucked under right elbow
        left_hand=HandParams(-0.82, 0.28, 0.06, 0.72, "open", 75.0),
        right_hand=HandParams(0.82, 0.24, 0.26, 0.42, "fist", -22.0),
        body_tilt=-4.0,
        floating_prop="light_bulb",
    ),
    "searching": Pose(
        name="searching",
        face=FaceParams(
            eye_open=0.72,
            eye_shape="narrow",
            pupil_x=0.35,
            brow_angle_left=12.0,
            brow_angle_right=12.0,
            brow_height=-0.2,
            mouth_curve=0.05,
        ),
        # Left hand shades eyes, right hand holds magnifier
        left_hand=HandParams(-0.82, 0.18, -0.45, -0.35, "open", 65.0),
        right_hand=HandParams(0.88, 0.22, 1.06, 0.04, "fist", -15.0, held_item="magnifier"),
        body_offset_x=0.04,
    ),
    "focused": Pose(
        name="focused",
        face=FaceParams(
            eye_open=0.72,
            eye_shape="narrow",
            brow_angle_left=12.0,
            brow_angle_right=12.0,
            brow_height=-0.25,
            mouth_curve=0.05,
        ),
        left_hand=_left_rest(hy=0.22, pose="fist"),
        right_hand=_right_rest(hy=0.22, pose="fist", held="notepad"),
    ),
    "surprised": Pose(
        name="surprised",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="wide",
            brow_height=0.75,
            mouth_curve=0.0,
            mouth_open=0.72,
        ),
        left_hand=HandParams(-0.88, 0.20, -1.12, -0.10, "open", 25.0),
        right_hand=HandParams(0.88, 0.20, 1.12, -0.10, "open", -25.0),
        body_offset_y=-0.05,
    ),
    "confused": Pose(
        name="confused",
        face=FaceParams(
            eye_open=0.92,
            eye_shape="round",
            pupil_x=-0.25,
            brow_angle_left=-16.0,
            brow_angle_right=18.0,
            brow_height=0.1,
            mouth_curve=0.0,
            mouth_wavy=True,
        ),
        # Shrug with both palms up
        left_hand=HandParams(-0.88, 0.20, -1.14, -0.02, "open", -65.0),
        right_hand=HandParams(0.88, 0.20, 1.14, -0.02, "open", 65.0),
        body_tilt=-6.0,
        floating_prop="question_mark",
    ),
    "sad": Pose(
        name="sad",
        face=FaceParams(
            eye_open=0.80,
            eye_shape="worried",
            pupil_y=0.25,
            brow_angle_left=-22.0,
            brow_angle_right=-22.0,
            brow_height=0.15,
            mouth_curve=-0.45,
            tear=True,
        ),
        left_hand=_left_rest(hy=0.46, pose="open", rot=-8.0),
        right_hand=_right_rest(hy=0.46, pose="open", rot=8.0),
        body_offset_y=0.05,
    ),
    "apologetic": Pose(
        name="apologetic",
        face=FaceParams(
            eye_open=0.90,
            eye_shape="worried",
            brow_angle_left=-20.0,
            brow_angle_right=-20.0,
            brow_height=0.25,
            mouth_curve=0.22,
            cheek_blush=0.35,
            sweat=True,
        ),
        left_hand=HandParams(-0.88, 0.24, -0.58, 0.44, "open", 35.0),
        right_hand=HandParams(0.88, 0.24, 0.58, 0.44, "open", -35.0),
        body_tilt=-4.0,
    ),
    "sleepy": Pose(
        name="sleepy",
        face=FaceParams(
            eye_open=0.42,
            eye_shape="round",
            pupil_y=0.20,
            brow_height=-0.25,
            mouth_curve=0.05,
            mouth_open=0.15,
        ),
        left_hand=_left_rest(hy=0.42, pose="open"),
        right_hand=_right_rest(hy=0.42, pose="open"),
        body_tilt=4.0,
    ),
    "sleeping": Pose(
        name="sleeping",
        face=FaceParams(
            eye_open=0.0,
            eye_shape="round",
            brow_height=-0.20,
            mouth_curve=0.12,
            mouth_open=0.10,
        ),
        # Hands tucked under head
        left_hand=HandParams(-0.82, 0.22, -0.35, 0.52, "open", 70.0),
        right_hand=HandParams(0.82, 0.22, 0.35, 0.52, "open", -70.0),
        body_tilt=5.0,
        floating_prop="z_letters",
    ),
    "error": Pose(
        name="error",
        face=FaceParams(
            eye_open=0.90,
            eye_shape="worried",
            brow_angle_left=-24.0,
            brow_angle_right=-24.0,
            brow_height=0.20,
            mouth_curve=-0.42,
            sweat=True,
        ),
        # Hands raised near head
        left_hand=HandParams(-0.88, 0.16, -0.96, -0.40, "open", 28.0),
        right_hand=HandParams(0.88, 0.16, 0.96, -0.40, "open", -28.0),
    ),
    "proud": Pose(
        name="proud",
        face=FaceParams(
            eye_open=0.82,
            eye_shape="happy_arc",
            brow_angle_left=8.0,
            brow_angle_right=-8.0,
            brow_height=0.30,
            mouth_curve=0.78,
        ),
        # Hands on hips, chin up
        left_hand=HandParams(-0.90, 0.22, -0.82, 0.38, "fist", 25.0),
        right_hand=HandParams(0.90, 0.22, 0.82, 0.38, "fist", -25.0),
        body_offset_y=-0.06,
    ),
    "love": Pose(
        name="love",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="heart",
            mouth_curve=0.88,
            cheek_blush=0.85,
        ),
        left_hand=HandParams(-0.86, 0.22, -0.58, 0.16, "open", 20.0),
        right_hand=HandParams(0.86, 0.22, 0.58, 0.16, "open", -20.0),
        floating_prop="heart",
    ),
    "wink": Pose(
        name="wink",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="wink_right",
            brow_height=0.25,
            mouth_curve=0.72,
            cheek_blush=0.35,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.88, 0.22, 1.06, -0.08, "point", -12.0),
        body_tilt=4.0,
    ),
    "tired": Pose(
        name="tired",
        face=FaceParams(
            eye_open=0.32,
            eye_shape="round",
            brow_angle_left=-10.0,
            brow_angle_right=-10.0,
            brow_height=-0.35,
            mouth_curve=-0.12,
        ),
        left_hand=_left_rest(hy=0.48, pose="open"),
        right_hand=_right_rest(hy=0.48, pose="open"),
        body_offset_y=0.04,
    ),
    "greeting": Pose(
        name="greeting",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="round",
            brow_height=0.35,
            mouth_curve=0.78,
            cheek_blush=0.35,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.88, 0.18, 1.12, -0.34, "open", -18.0),
        body_tilt=-4.0,
    ),
    "greeting_return": Pose(
        name="greeting_return",
        face=FaceParams(
            eye_open=0.95,
            eye_shape="happy_arc",
            brow_height=0.45,
            mouth_curve=0.90,
            mouth_open=0.42,
            cheek_blush=0.55,
        ),
        left_hand=HandParams(-0.88, 0.18, -1.12, -0.34, "open", 18.0),
        right_hand=HandParams(0.88, 0.18, 1.12, -0.34, "open", -18.0),
        body_offset_y=-0.05,
        floating_prop="heart",
    ),
    "goodbye": Pose(
        name="goodbye",
        face=FaceParams(
            eye_open=0.95,
            eye_shape="round",
            brow_height=0.20,
            mouth_curve=0.62,
            cheek_blush=0.30,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.88, 0.18, 1.12, -0.30, "open", -16.0),
    ),
    "hover": Pose(
        name="hover",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="round",
            brow_height=0.22,
            mouth_curve=0.48,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.88, 0.20, 1.08, -0.14, "open", -14.0),
    ),
    "listening": Pose(
        name="listening",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="wide",
            pupil_x=0.20,
            brow_height=0.25,
            mouth_curve=0.32,
        ),
        left_hand=HandParams(-0.86, 0.24, -0.78, 0.14, "open", 55.0),
        right_hand=HandParams(0.86, 0.24, 0.78, 0.14, "open", -55.0),
    ),
    "talking": Pose(
        name="talking",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="round",
            mouth_curve=0.40,
            mouth_open=0.45,
        ),
        left_hand=HandParams(-0.88, 0.22, -1.04, 0.10, "open", 25.0),
        right_hand=HandParams(0.88, 0.22, 1.04, 0.04, "point", -20.0),
    ),
    "thanks": Pose(
        name="thanks",
        face=FaceParams(
            eye_open=0.85,
            eye_shape="happy_arc",
            brow_height=0.25,
            mouth_curve=0.85,
            cheek_blush=0.90,
        ),
        left_hand=HandParams(-0.84, 0.22, -0.58, 0.08, "open", 22.0),
        right_hand=HandParams(0.84, 0.22, 0.58, 0.08, "open", -22.0),
        floating_prop="heart",
    ),
    "drag": Pose(
        name="drag",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="wide",
            pupil_y=-0.35,
            brow_height=0.55,
            mouth_curve=0.0,
            mouth_open=0.45,
        ),
        # Hands holding onto top edge
        left_hand=HandParams(-0.78, 0.08, -0.68, -0.82, "fist", 12.0),
        right_hand=HandParams(0.78, 0.08, 0.68, -0.82, "fist", -12.0),
    ),
    "water": Pose(
        name="water",
        face=FaceParams(
            eye_open=0.95,
            eye_shape="round",
            brow_height=0.25,
            mouth_curve=0.68,
            cheek_blush=0.35,
        ),
        # Left hand holds water bottle raised toward mouth, right hand gives thumbs up
        left_hand=HandParams(-0.88, 0.20, -0.78, -0.18, "fist", 16.0, held_item="water_bottle"),
        right_hand=HandParams(0.88, 0.22, 1.08, -0.06, "point", -8.0),
    ),
    "stretch": Pose(
        name="stretch",
        face=FaceParams(
            eye_open=0.70,
            eye_shape="happy_arc",
            brow_height=0.30,
            mouth_curve=0.65,
        ),
        # Both arms stretch up
        left_hand=HandParams(-0.86, 0.14, -0.96, -0.72, "open", 15.0),
        right_hand=HandParams(0.86, 0.14, 0.96, -0.72, "open", -15.0),
        body_offset_y=-0.06,
    ),
    "eyes": Pose(
        name="eyes",
        face=FaceParams(
            eye_open=0.0,
            eye_shape="round",
            mouth_curve=0.35,
        ),
        # Hands gently cover/shade eyes
        left_hand=HandParams(-0.84, 0.18, -0.34, -0.04, "open", 20.0),
        right_hand=HandParams(0.84, 0.18, 0.34, -0.04, "open", -20.0),
    ),
    "posture": Pose(
        name="posture",
        face=FaceParams(
            eye_open=0.95,
            eye_shape="round",
            brow_height=0.25,
            mouth_curve=0.72,
        ),
        # Hands on hips, chest up
        left_hand=HandParams(-0.90, 0.24, -0.78, 0.40, "fist", 30.0),
        right_hand=HandParams(0.90, 0.24, 0.78, 0.40, "fist", -30.0),
        body_offset_y=-0.07,
    ),
    "walk": Pose(
        name="walk",
        face=FaceParams(
            eye_open=1.0,
            eye_shape="round",
            brow_height=0.20,
            mouth_curve=0.68,
            cheek_blush=0.3,
        ),
        left_hand=HandParams(-0.88, 0.22, -1.04, 0.08, "open", 26.0),
        right_hand=HandParams(0.88, 0.22, 1.04, 0.44, "open", -24.0),
        body_tilt=4.0,
    ),
    "wind_down": Pose(
        name="wind_down",
        face=FaceParams(
            eye_open=0.55,
            eye_shape="round",
            brow_height=-0.15,
            mouth_curve=0.45,
            cheek_blush=0.25,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.88, 0.22, 0.96, 0.04, "fist", -8.0, held_item="coffee_cup"),
    ),
    "task_done": Pose(
        name="task_done",
        face=FaceParams(
            eye_open=0.90,
            eye_shape="happy_arc",
            brow_height=0.30,
            mouth_curve=0.82,
            cheek_blush=0.55,
        ),
        left_hand=_left_rest(hy=0.26, pose="open", rot=16.0),
        right_hand=HandParams(0.88, 0.20, 1.08, -0.14, "thumbs_up", -6.0),
        body_offset_y=-0.05,
        floating_prop="sparkle",
    ),
    "sunny": Pose(
        name="sunny",
        face=FaceParams(
            eye_open=0.90,
            eye_shape="happy_arc",
            brow_height=0.25,
            mouth_curve=0.78,
            cheek_blush=0.40,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.88, 0.22, 1.04, 0.0, "fist", -8.0, held_item="sunglasses"),
        body_offset_y=-0.04,
        floating_prop="sun",
    ),
    "rain": Pose(
        name="rain",
        face=FaceParams(
            eye_open=0.95,
            eye_shape="round",
            brow_height=0.10,
            mouth_curve=0.40,
        ),
        left_hand=_left_rest(),
        right_hand=HandParams(0.88, 0.20, 1.04, -0.06, "fist", -8.0, held_item="umbrella"),
    ),
}


_STATE_TO_POSE_NAME: dict[str, str] = {
    "idle": "neutral",
    "hover": "hover",
    "wave": "greeting",
    "greeting": "greeting",
    "greeting_return": "greeting_return",
    "goodbye": "goodbye",
    "listening": "listening",
    "thinking": "thinking",
    "searching": "searching",
    "focused": "focused",
    "talking": "talking",
    "happy": "happy",
    "very_happy": "very_happy",
    "excited": "excited",
    "curious": "curious",
    "surprised": "surprised",
    "confused": "confused",
    "sad": "sad",
    "apologetic": "apologetic",
    "sleepy": "sleepy",
    "sleeping": "sleeping",
    "error": "error",
    "proud": "proud",
    "love": "love",
    "wink": "wink",
    "tired": "tired",
    "thanks": "thanks",
    "drag": "drag",
    "water": "water",
    "stretch": "stretch",
    "eyes": "eyes",
    "posture": "posture",
    "walk": "walk",
    "wind_down": "wind_down",
    "wind-down": "wind_down",
    "summary": "happy",
    "sunny": "sunny",
    "rain": "rain",
    "custom": "happy",
}


def pose_for_state(state: object) -> Pose:
    """Return the canonical Pose mapped to a state enum value or reminder kind."""
    key = state.value if hasattr(state, "value") else str(state)
    norm = str(key).strip().lower()
    pose_name = _STATE_TO_POSE_NAME.get(norm, "neutral")
    return POSES[pose_name]


def pose_with_overrides(
    base: Pose,
    *,
    face_patch: dict[str, object] | None = None,
    left_patch: dict[str, object] | None = None,
    right_patch: dict[str, object] | None = None,
    body_offset_x: float | None = None,
    body_offset_y: float | None = None,
    body_tilt: float | None = None,
) -> Pose:
    """Create a modified Pose from ``base`` with explicit dataclasses field overrides."""
    face = replace(base.face, **face_patch) if face_patch else base.face
    lh = replace(base.left_hand, **left_patch) if left_patch else base.left_hand
    rh = replace(base.right_hand, **right_patch) if right_patch else base.right_hand
    return replace(
        base,
        face=face,
        left_hand=lh,
        right_hand=rh,
        body_offset_x=base.body_offset_x if body_offset_x is None else body_offset_x,
        body_offset_y=base.body_offset_y if body_offset_y is None else body_offset_y,
        body_tilt=base.body_tilt if body_tilt is None else body_tilt,
    )


_APOLOGETIC_RE = re.compile(
    r"\b(?:sorry|apologize|apologise|unfortunately|regret|couldn't|failed|unable)\b",
    re.IGNORECASE,
)
_VERY_HAPPY_RE = re.compile(
    r"\b(?:great|congrats|congratulations|awesome|wonderful|fantastic|yay|hooray)\b",
    re.IGNORECASE,
)
_THANKS_RE = re.compile(
    r"^\s*(?:thanks|thank\s+you|thx|ty|appreciate\s+it)\b",
    re.IGNORECASE,
)


def extract_last_sentence(text: str) -> str:
    """Extract the final non-empty sentence or clause from a reply."""
    stripped = text.strip()
    if not stripped:
        return ""
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    tail = lines[-1] if lines else stripped
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", tail) if p.strip()]
    return parts[-1] if parts else tail


def detect_emotion_cue(reply_text: str) -> str | None:
    """Detect an emotion pose name from the last sentence of ``reply_text`` (0 LLM calls)."""
    last = extract_last_sentence(reply_text)
    if not last:
        return None
    if _APOLOGETIC_RE.search(last):
        return "apologetic"
    if _VERY_HAPPY_RE.search(last):
        return "very_happy"
    if last.endswith("?"):
        return "curious"
    return None


def is_thanks_message(user_text: str) -> bool:
    """Return True if a user message is expressing gratitude."""
    return bool(_THANKS_RE.match(user_text.strip()))
