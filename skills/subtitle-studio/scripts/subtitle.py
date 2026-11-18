#!/usr/bin/env python3
"""Run this checkout's subtitle CLI without changing the caller's directory."""

import os
import sys
from pathlib import Path


def is_project(path: Path) -> bool:
    return (path / "pyproject.toml").is_file() and (
        path / "src" / "subtitle_cli" / "cli.py"
    ).is_file()


def find_project() -> Path:
    override = os.environ.get("SUBTITLE_CLI_PROJECT")
    if override:
        project = Path(override).expanduser().resolve()
        if not is_project(project):
            raise ValueError(
                f"SUBTITLE_CLI_PROJECT is not a subtitle-cli checkout: {project}"
            )
        return project
    directories = (*Path(__file__).resolve().parents, Path.cwd(), *Path.cwd().parents)
    for directory in directories:
        if is_project(directory):
            return directory
    raise ValueError("Set SUBTITLE_CLI_PROJECT to your subtitle-cli checkout.")


def main() -> int:
    try:
        project = find_project()
        executable = project / ".venv" / "bin" / "subtitle"
        if not os.access(executable, os.X_OK):
            raise ValueError(
                f"CLI is not installed in {project}. Run uv sync --locked there; "
                "add --extra mlx for local speech recognition."
            )
        os.execv(str(executable), [str(executable), *sys.argv[1:]])
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
