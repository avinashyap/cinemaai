"""API settings — typed, validated, loaded once at import.

Every tunable the HTTP layer needs comes from here. Nothing below the API
package reads os.environ directly, so a missing or malformed variable is
reported once, at startup, with a clear message — never as a confusing failure
midway through a user's request.

Deliberately dependency-free: pydantic is already a project dependency, but
pydantic-settings is not, and the whole surface is a dozen variables.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


class SettingsError(RuntimeError):
    """A configuration value is present but unusable."""


def _load_dotenv() -> None:
    """Load the repo-root .env before any value is read.

    Done at import time so it works no matter how the process was started —
    `uvicorn cinemaai.api.app:app`, the console script, a test, or Docker.
    Real environment variables always win over the file, which is what lets a
    container override .env without editing it.

    Hand-rolled rather than pulling in python-dotenv: the format we need is a
    dozen KEY=value lines, and the backend's dependency list is deliberately
    short.
    """
    env_file = _repo_root() / ".env"
    try:
        raw = env_file.read_text(encoding="utf-8")
    except OSError:
        return
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SettingsError(
            f"{name} must be an integer, got {raw!r}") from exc


def _env_flag(name: str, default: bool = False) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _repo_root() -> Path:
    """The monorepo root — four parents up from src/cinemaai/api/settings.py.

    Resolved from __file__ rather than cwd so the memory store lands in the
    same directory whether the server is launched from the repo root, from
    backend/, or by a process manager with an arbitrary working directory.
    That cwd-dependence is exactly the bug the Node store had.
    """
    return Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class Settings:
    """Read-only view over the API's environment."""

    # ---- server ----
    port: int = 8787
    # Dual-stack by default, matching the Node server's behaviour. Binding
    # "127.0.0.1" makes the IPv4 loopback the only listener, so a client that
    # resolves "localhost" to ::1 first — curl and most HTTP clients do — waits
    # for that connection to be refused before retrying IPv4. That shows up as
    # a flat ~200ms added to every single request. "::" with dual-stack
    # accepts both families and is also what Docker needs.
    host: str = "::"
    debug: bool = False

    # ---- providers ----
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-5-sonnet-latest"

    # ---- outbound email (deliverable PDF) ----
    # Standard SMTP — works with Gmail, Outlook, or any provider's SMTP
    # credentials. Absent by default: emailing the deliverable then falls back
    # to "download the PDF yourself" rather than failing the request.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True

    # ---- paths ----
    repo_root: Path = field(default_factory=_repo_root)
    memory_root: Path = field(default_factory=lambda: _repo_root() / "memory")

    # ---- upstream network ----
    # The client (BackendProvider.js) enforces an 8s first-token and 30s total
    # ceiling. Server-side timeouts must sit ABOVE those so the client's own
    # error messages win the race and users see the actionable message.
    connect_timeout: float = 10.0
    read_timeout: float = 60.0

    @classmethod
    def load(cls) -> "Settings":
        root = _repo_root()
        memory_root = Path(_env("CINEMAAI_MEMORY_DIR") or (root / "memory"))
        if not memory_root.is_absolute():
            memory_root = (root / memory_root).resolve()
        return cls(
            port=_env_int("PORT", 8787),
            host=_env("HOST", "::"),
            debug=_env_flag("DEBUG_LLM"),
            openai_api_key=_env("OPENAI_API_KEY"),
            openai_model=_env("OPENAI_MODEL", "gpt-4o-mini"),
            anthropic_api_key=_env("ANTHROPIC_API_KEY"),
            anthropic_model=_env("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest"),
            repo_root=root,
            memory_root=memory_root,
            smtp_host=_env("SMTP_HOST"),
            smtp_port=_env_int("SMTP_PORT", 587),
            smtp_user=_env("SMTP_USER"),
            smtp_password=_env("SMTP_PASSWORD"),
            smtp_from=_env("SMTP_FROM") or _env("SMTP_USER"),
            smtp_use_tls=_env_flag("SMTP_USE_TLS", True),
        )

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password)

    # ------------------------------------------------------------------ report
    def configured_providers(self) -> list[str]:
        """Providers that actually have a key. Used for the health endpoint."""
        out = []
        if self.openai_api_key:
            out.append("openai")
        if self.anthropic_api_key:
            out.append("anthropic")
        return out

    def startup_banner(self) -> list[str]:
        """Lines logged once at boot — makes misconfiguration obvious.

        Never prints a key, only whether one is present.
        """
        providers = self.configured_providers()
        lines = [
            f"memory root : {self.memory_root}",
            f"providers   : {', '.join(providers) if providers else 'NONE'}",
        ]
        if not providers:
            lines.append(
                "  no provider key set — Atlas will serve its built-in "
                "templated responses (this is a supported mode, not an error)")
        return lines


_load_dotenv()
settings = Settings.load()
