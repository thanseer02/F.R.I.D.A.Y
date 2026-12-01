"""Frozen GUI entrypoint launching `friday desktop` without terminal."""

from __future__ import annotations

import sys

from friday.desktop.app import launch_desktop


def main() -> int:
    restart = "--restart" in sys.argv[1:]
    return launch_desktop(restart=restart)


if __name__ == "__main__":
    raise SystemExit(main())
