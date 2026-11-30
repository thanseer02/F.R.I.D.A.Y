"""Unit tests for the pure-Python CharacterAnimator state machine."""

from __future__ import annotations

import random

from friday.desktop.animator import CharacterAnimator, CharacterState


def test_animator_lifecycle_transitions_and_idle_timer_off() -> None:
    anim = CharacterAnimator(happy_duration=1.0, error_shake_duration=0.5)

    assert anim.state == CharacterState.IDLE
    assert anim.needs_animation_timer() is False

    anim.transition_to(CharacterState.THINKING)
    assert anim.needs_animation_timer() is True
    assert anim.tick(0.1) is True

    anim.on_token()
    assert anim.state == CharacterState.TALKING
    assert anim.needs_animation_timer() is True

    anim.transition_to(CharacterState.HAPPY)
    assert anim.needs_animation_timer() is True
    # Advance past happy_duration -> automatically returns to IDLE and stops timer
    keep_running = anim.tick(1.05)
    assert keep_running is False
    assert anim.state == CharacterState.IDLE
    assert anim.needs_animation_timer() is False


def test_animator_error_shake_stops_timer_and_sleep_is_static() -> None:
    anim = CharacterAnimator(error_shake_duration=0.5)

    anim.transition_to(CharacterState.ERROR, error_message="Ollama isn't running")
    assert anim.needs_animation_timer() is True
    assert anim.tick(0.2) is True
    # Once shake duration completes, animation clock stops
    assert anim.tick(0.4) is False
    assert anim.state == CharacterState.ERROR
    assert anim.error_message == "Ollama isn't running"

    anim.transition_to(CharacterState.SLEEPING)
    assert anim.needs_animation_timer() is False
    pose = anim.compute_pose()
    assert pose.eye_openness == 0.0


def test_animator_blink_bounds_and_pause_and_reduce_motion() -> None:
    anim = CharacterAnimator(rng=random.Random(42))
    for _ in range(50):
        delay = anim.next_blink_delay_seconds()
        assert 3.0 <= delay <= 6.0

    assert anim.start_blink() is True
    assert anim.compute_pose().eye_openness < 0.2
    assert anim.end_blink() is True
    assert anim.compute_pose().eye_openness == 1.0

    anim.transition_to(CharacterState.THINKING)
    assert anim.needs_animation_timer() is True
    anim.set_paused(True)
    assert anim.needs_animation_timer() is False
    anim.set_paused(False)
    assert anim.needs_animation_timer() is True

    rm_anim = CharacterAnimator(reduce_motion=True)
    rm_anim.transition_to(CharacterState.THINKING)
    assert rm_anim.needs_animation_timer() is False
    assert rm_anim.start_blink() is False
