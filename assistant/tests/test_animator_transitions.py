"""Unit tests for animator pose transitions, mouth sync, glance/blink bounds, and idle timers."""

from __future__ import annotations

import random

from friday.desktop.animator import CharacterAnimator, CharacterState


def test_pose_transition_interpolates_over_200ms() -> None:
    anim = CharacterAnimator(transition_duration=0.20)
    anim.transition_to(CharacterState.THINKING)

    # Halfway through transition: hand_y should sit between neutral (0.34) and thinking (0.42 / -0.45 etc.)
    p_start = anim.compute_pose().pose
    anim.tick(0.10)
    p_mid = anim.compute_pose().pose
    anim.tick(0.12)
    p_end = anim.compute_pose().pose

    assert p_start.face.brow_angle_left != p_end.face.brow_angle_left
    assert p_start.face.brow_angle_left < p_mid.face.brow_angle_left < p_end.face.brow_angle_left or (
        p_start.face.brow_angle_left > p_mid.face.brow_angle_left > p_end.face.brow_angle_left
    )


def test_mouth_sync_and_sentence_break_gestures() -> None:
    anim = CharacterAnimator()
    anim.transition_to(CharacterState.THINKING)
    anim.on_token("Hello ")
    open1 = anim.compute_pose().pose.face.mouth_open
    anim.on_token("world.")
    open2 = anim.compute_pose().pose.face.mouth_open

    assert anim.state == CharacterState.TALKING
    assert open1 != open2  # mouth opening alternates on token arrival
    assert anim._talk_gesture_idx == 1  # incremented on sentence punctuation


def test_blink_and_glance_bounds_and_idle_has_no_timer() -> None:
    anim = CharacterAnimator(rng=random.Random(7))
    assert anim.state == CharacterState.IDLE
    assert anim.needs_animation_timer() is False

    for _ in range(40):
        blink_d = anim.next_blink_delay_seconds()
        glance_d = anim.next_glance_delay_seconds()
        assert 3.0 <= blink_d <= 6.0
        assert 8.0 <= glance_d <= 15.0

    assert anim.start_glance() is True
    assert anim.compute_pose().look_x != 0.0 or anim.compute_pose().look_y != 0.0
    assert anim.end_glance() is True
    assert anim.compute_pose().look_x == 0.0

    anim.transition_to(CharacterState.TIRED)
    assert anim.needs_animation_timer() is False
    anim.transition_to(CharacterState.SLEEPING)
    assert anim.needs_animation_timer() is False
