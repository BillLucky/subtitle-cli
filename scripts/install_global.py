#!/usr/bin/env python3
"""Link this checkout's subtitle command into the user's local bin directory."""

import os
import sys
from pathlib import Path


def main() -> int:
    project = Path(__file__).resolve().parents[1]
    source = project / ".venv/bin/subtitle"
    target_dir = Path.home() / ".local/bin"
    target = target_dir / "subtitle"
    if not os.access(source, os.X_OK):
        print("Run uv sync --locked in the repository first.", file=sys.stderr)
        return 2
    target_dir.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() and target.resolve() == source:
        print(f"Already installed: {target}")
    elif target.exists() or target.is_symlink():
        print(f"Existing command needs inspection: {target}", file=sys.stderr)
        return 2
    else:
        target.symlink_to(source)
        print(f"Installed: {target} -> {source}")
    if str(target_dir) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f"Add {target_dir} to your shell PATH.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
