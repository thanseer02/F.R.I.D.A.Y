"""Unit tests for one-time migration from legacy `assistant` folders to `friday`."""

from __future__ import annotations

from pathlib import Path

from friday.platform.paths import MIGRATION_MARKER, AppPaths, migrate_legacy_app_data


def _make_paths(root: Path, app_name: str) -> AppPaths:
    base = root / app_name
    return AppPaths(
        config_dir=base / "config",
        data_dir=base / "data",
        cache_dir=base / "cache",
        log_dir=base / "logs",
    )


def test_migration_runs_once_preserves_old_and_never_overwrites(tmp_path: Path) -> None:
    old_paths = _make_paths(tmp_path, "assistant")
    new_paths = _make_paths(tmp_path, "friday")

    # Populate legacy assistant folders
    old_paths.config_dir.mkdir(parents=True)
    old_paths.data_dir.mkdir(parents=True)
    (old_paths.config_dir / "config.toml").write_text('[persona]\nname = "Old"\n', encoding="utf-8")
    (old_paths.data_dir / "memory.db").write_text("legacy-sqlite-data", encoding="utf-8")

    # Pre-existing config in Friday must NOT be overwritten
    new_paths.config_dir.mkdir(parents=True)
    (new_paths.config_dir / "config.toml").write_text('[persona]\nname = "Existing"\n', encoding="utf-8")

    copied_first = migrate_legacy_app_data(new_paths=new_paths, old_paths=old_paths)

    assert (new_paths.data_dir / MIGRATION_MARKER).is_file()
    assert new_paths.data_dir / "memory.db" in copied_first
    assert new_paths.config_dir / "config.toml" not in copied_first

    # Existing destination file remained untouched
    assert (new_paths.config_dir / "config.toml").read_text(encoding="utf-8") == (
        '[persona]\nname = "Existing"\n'
    )
    # Missing file was copied from legacy folder
    assert (new_paths.data_dir / "memory.db").read_text(encoding="utf-8") == "legacy-sqlite-data"
    # Legacy files were NOT deleted
    assert (old_paths.config_dir / "config.toml").is_file()
    assert (old_paths.data_dir / "memory.db").is_file()

    # Add a new file to legacy folder and remove memory.db from Friday:
    # second migration call must NOT run again.
    (old_paths.data_dir / "extra.db").write_text("later-file", encoding="utf-8")
    (new_paths.data_dir / "memory.db").unlink()

    copied_second = migrate_legacy_app_data(new_paths=new_paths, old_paths=old_paths)
    assert copied_second == []
    assert not (new_paths.data_dir / "memory.db").exists()
    assert not (new_paths.data_dir / "extra.db").exists()
