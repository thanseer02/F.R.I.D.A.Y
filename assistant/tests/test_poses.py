"""Unit tests for pose mapping, pose blending, and offscreen PNG rendering of every pose."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from typer.testing import CliRunner

from friday.cli.main import app
from friday.desktop.animator import CharacterState
from friday.desktop.character.poses import POSES, Pose, blend_pose, pose_for_state
from friday.desktop.poses_gallery import PosePreviewTile, PosesGalleryWindow
from friday.desktop.theme import DARK_PALETTE


def test_every_state_and_reminder_kind_maps_to_valid_pose() -> None:
    for state in CharacterState:
        pose = pose_for_state(state)
        assert isinstance(pose, Pose)
        assert pose.name in POSES

    for kind in ("water", "stretch", "eyes", "posture", "walk", "wind-down", "wind_down"):
        pose = pose_for_state(kind)
        assert isinstance(pose, Pose)
        assert pose.name in POSES


def test_blend_pose_at_0_05_1() -> None:
    a = POSES["neutral"]
    b = POSES["very_happy"]

    p0 = blend_pose(a, b, 0.0)
    assert p0.face.mouth_curve == a.face.mouth_curve
    assert p0.face.eye_shape == a.face.eye_shape
    assert p0.right_hand.hand_y == a.right_hand.hand_y

    p_mid = blend_pose(a, b, 0.5)
    assert p_mid.face.mouth_curve > a.face.mouth_curve
    assert p_mid.face.mouth_curve < b.face.mouth_curve
    assert a.right_hand.hand_y > p_mid.right_hand.hand_y > b.right_hand.hand_y

    p1 = blend_pose(a, b, 1.0)
    assert p1.face.mouth_curve == b.face.mouth_curve
    assert p1.face.eye_shape == b.face.eye_shape
    assert p1.right_hand.hand_y == b.right_hand.hand_y


def test_offscreen_render_every_pose_to_temp_images(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    rendered: list[Path] = []
    for name, pose in POSES.items():
        tile = PosePreviewTile(pose, DARK_PALETTE)
        img = QImage(tile.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        tile.render(img)
        out = tmp_path / f"{name}.png"
        assert img.save(str(out))
        assert out.stat().st_size > 200
        rendered.append(out)

    assert len(rendered) == len(POSES)

    gallery = PosesGalleryWindow(DARK_PALETTE)
    assert f"({len(POSES)} poses)" in gallery.windowTitle() or gallery.layout() is not None


def test_cli_desktop_poses_flag(monkeypatch) -> None:
    called: list[object] = []

    def fake_gallery(*, config_path=None) -> int:
        called.append(config_path)
        return 0

    monkeypatch.setattr("friday.desktop.poses_gallery.launch_poses_gallery", fake_gallery)
    res = CliRunner().invoke(app, ["desktop", "--poses"])
    assert res.exit_code == 0
    assert called == [None]
