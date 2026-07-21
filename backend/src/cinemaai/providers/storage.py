"""StorageProvider implementations."""
from __future__ import annotations

from pathlib import Path

from .base import StorageProvider


class LocalStorageProvider(StorageProvider):
    """Filesystem-backed artifact store rooted at `root`.

    Keys are relative POSIX paths ('artifacts/01_research.json'); the root
    stays an implementation detail so an S3/GCS provider can swap in without
    touching callers.
    """

    name = "local"

    def __init__(self, root: Path) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not str(path).startswith(str(self._root.resolve())):
            raise ValueError(f"storage key escapes root: {key}")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def write_text(self, key: str, content: str) -> str:
        path = self._resolve(key)
        path.write_text(content, encoding="utf-8")
        return str(path)

    def write_bytes(self, key: str, content: bytes) -> str:
        path = self._resolve(key)
        path.write_bytes(content)
        return str(path)

    def read_text(self, key: str) -> str:
        return self._resolve(key).read_text(encoding="utf-8")

    def exists(self, key: str) -> bool:
        return self._resolve(key).exists()


class InMemoryStorageProvider(StorageProvider):
    """Test double; no disk I/O."""

    name = "memory"

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}

    def write_text(self, key: str, content: str) -> str:
        self.store[key] = content.encode()
        return f"memory://{key}"

    def write_bytes(self, key: str, content: bytes) -> str:
        self.store[key] = content
        return f"memory://{key}"

    def read_text(self, key: str) -> str:
        return self.store[key].decode()

    def exists(self, key: str) -> bool:
        return key in self.store
