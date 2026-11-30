"""Cross-platform application directories via platformdirs and legacy migration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil

from platformdirs import user_cache_dir, user_config_dir, user_data_dir, user_log_dir

MIGRATION_MARKER = ".migrated_from_assistant"


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Resolved OS-appropriate user directories for config, data, cache, and logs."""

    config_dir: Path
    data_dir: Path
    cache_dir: Path
    log_dir: Path

    @property
    def user_config_file(self) -> Path:
        """Return the user override TOML configuration path."""
        return self.config_dir / "config.toml"


def get_app_paths(app_name: str = "friday") -> AppPaths:
    """Resolve user directories using platformdirs without creating them eagerly."""
    return AppPaths(
        config_dir=Path(user_config_dir(appname=app_name, appauthor=False)),
        data_dir=Path(user_data_dir(appname=app_name, appauthor=False)),
        cache_dir=Path(user_cache_dir(appname=app_name, appauthor=False)),
        log_dir=Path(user_log_dir(appname=app_name, appauthor=False)),
    )


def _copy_tree_no_overwrite(src_dir: Path, dst_dir: Path) -> list[Path]:
    copied: list[Path] = []
    if not src_dir.is_dir():
        return copied
    for src_file in sorted(src_dir.rglob("*")):
        if not src_file.is_file():
            continue
        rel = src_file.relative_to(src_dir)
        dst_file = dst_dir / rel
        if dst_file.exists():
            continue
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)
        copied.append(dst_file)
    return copied


def migrate_legacy_app_data(
    new_paths: AppPaths | None = None,
    old_paths: AppPaths | None = None,
) -> list[Path]:
    """Copy legacy `assistant` config/data files into `friday` once without overwriting.

    Leaves the legacy `assistant` directories untouched. Returns the list of
    newly copied destination files (empty if already migrated or nothing to copy).
    """
    target = new_paths or get_app_paths("friday")
    legacy = old_paths or get_app_paths("assistant")

    marker = target.data_dir / MIGRATION_MARKER
    if marker.exists():
        return []

    copied: list[Path] = []
    if legacy.config_dir != target.config_dir:
        copied.extend(_copy_tree_no_overwrite(legacy.config_dir, target.config_dir))
    if legacy.data_dir != target.data_dir:
        copied.extend(_copy_tree_no_overwrite(legacy.data_dir, target.data_dir))

    target.data_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text("migrated\n", encoding="utf-8")
    return copied
