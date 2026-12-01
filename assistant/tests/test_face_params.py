"""Unit tests for FaceParams and HandParams clamping and interpolation."""

from __future__ import annotations

from friday.desktop.character.face import (
    FaceParams,
    blend_face_params,
    clamp_face_params,
)
from friday.desktop.character.hands import (
    HandParams,
    blend_hand_params,
    clamp_hand_params,
)


def test_face_params_clamped_to_valid_ranges() -> None:
    raw = FaceParams(
        eye_open=3.0,
        eye_shape="unknown_shape",
        pupil_x=-5.0,
        pupil_y=9.0,
        brow_angle_left=99.0,
        brow_angle_right=-99.0,
        brow_height=2.5,
        mouth_curve=-3.0,
        mouth_open=4.0,
        cheek_blush=-1.0,
    )
    clamped = clamp_face_params(raw)
    assert clamped.eye_open == 1.0
    assert clamped.eye_shape == "round"
    assert clamped.pupil_x == -1.0
    assert clamped.pupil_y == 1.0
    assert clamped.brow_angle_left == 35.0
    assert clamped.brow_angle_right == -35.0
    assert clamped.brow_height == 1.0
    assert clamped.mouth_curve == -1.0
    assert clamped.mouth_open == 1.0
    assert clamped.cheek_blush == 0.0


def test_hand_params_clamped_and_blended() -> None:
    raw = HandParams(
        shoulder_x=10.0,
        shoulder_y=-10.0,
        hand_x=5.0,
        hand_y=-5.0,
        finger_pose="invalid",
        rotation=540.0,
    )
    clamped = clamp_hand_params(raw)
    assert clamped.shoulder_x == 1.5
    assert clamped.shoulder_y == -1.5
    assert clamped.hand_x == 1.65
    assert clamped.hand_y == -1.65
    assert clamped.finger_pose == "open"
    assert clamped.rotation == 180.0

    a = HandParams(hand_x=0.8, hand_y=0.4, rotation=-10.0, finger_pose="open")
    b = HandParams(hand_x=1.2, hand_y=-0.2, rotation=30.0, finger_pose="point")
    mid = blend_hand_params(a, b, 0.5)
    assert abs(mid.hand_x - 1.0) < 1e-6
    assert abs(mid.hand_y - 0.1) < 1e-6
    assert abs(mid.rotation - 10.0) < 1e-6
    assert mid.finger_pose == "point"

    f_mid = blend_face_params(
        FaceParams(mouth_curve=0.0, mouth_open=0.0),
        FaceParams(mouth_curve=1.0, mouth_open=0.8),
        0.5,
    )
    assert abs(f_mid.mouth_curve - 0.5) < 1e-6
    assert abs(f_mid.mouth_open - 0.4) < 1e-6
