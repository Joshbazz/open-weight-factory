"""A folder of source code, read the way the fit checks need it: paths relative to its root, forward slashes."""
from __future__ import annotations

from pathlib import Path
from typing import Optional


class SourceFolder:
    def __init__(self, root: Path):
        self.root = Path(root)

    def read(self, path: str) -> Optional[str]:
        file = self.root / path
        return file.read_text(errors="replace") if file.is_file() else None

    def is_file(self, path: str) -> bool:
        return (self.root / path).is_file()

    def find(self, pattern: str) -> list[str]:
        return sorted(found.relative_to(self.root).as_posix() for found in self.root.glob(pattern) if found.is_file())
