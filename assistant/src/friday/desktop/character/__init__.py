"""Expressive vector character package (face, two hands, props, poses, and widget)."""

from __future__ import annotations

from friday.desktop.character.face import (
    VALID_EYE_SHAPES,
    FaceParams,
    FaceRenderer,
    blend_face_params,
    clamp_face_params,
)
from friday.desktop.character.hands import (
    VALID_FINGER_POSES,
    HandParams,
    HandsRenderer,
    blend_hand_params,
    clamp_hand_params,
)
from friday.desktop.character.poses import (
    POSES,
    Pose,
    blend_pose,
    detect_emotion_cue,
    ease_in_out_cubic,
    extract_last_sentence,
    is_thanks_message,
    pose_for_state,
    pose_with_overrides,
)
from friday.desktop.character.props import PROP_NAMES, PropRenderer
from friday.desktop.character.widget import (
    CharacterWidget,
    build_static_orb_pixmap,
    paint_character_pose,
)

__all__ = [
    "CharacterWidget",
    "FaceParams",
    "FaceRenderer",
    "HandParams",
    "HandsRenderer",
    "POSES",
    "PROP_NAMES",
    "Pose",
    "PropRenderer",
    "VALID_EYE_SHAPES",
    "VALID_FINGER_POSES",
    "blend_face_params",
    "blend_hand_params",
    "blend_pose",
    "build_static_orb_pixmap",
    "clamp_face_params",
    "clamp_hand_params",
    "detect_emotion_cue",
    "ease_in_out_cubic",
    "extract_last_sentence",
    "is_thanks_message",
    "paint_character_pose",
    "pose_for_state",
    "pose_with_overrides",
]
