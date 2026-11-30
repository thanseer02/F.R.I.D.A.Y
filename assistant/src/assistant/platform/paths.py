"""Cross-platform application directories via platformdirs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_cache_dir, user_config_dir, user_data_dir, user_log_dir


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


def get_app_paths(app_name: str = "assistant") -> AppPaths:
    """Resolve user directories using platformdirs without creating them eagerly."""
    return AppPaths(
        config_dir=Path(user_config_dir(appname=app_name, appauthor=False)),
        data_dir=Path(user_data_dir(appname=app_name, appauthor=False)),
        cache_dir=Path(user_cache_dir(appname=app_name, appauthor=False)),
        log_dir=Path(user_log_dir(appname=app_name, appauthor=False)),
    )
