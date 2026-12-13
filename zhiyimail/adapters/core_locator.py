"""Shared runtime path & zhiyimail-core binary locator (repo-independent)."""
from __future__ import annotations

from pathlib import Path
import shutil


def default_out_dir() -> str:
    """Default output directory under the caller's current working directory."""
    return str(Path.cwd() / "out")


def resolve_core_binary(explicit_path: str | None) -> str:
    """Locate zhiyimail-core via --core-bin -> PATH -> dev target/release."""
    if explicit_path:
        path = Path(explicit_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"zhiyimail-core binary not found: {path}")
        return str(path)
    in_path = shutil.which("zhiyimail-core")
    if in_path:
        return in_path
    repo_root = Path(__file__).resolve().parent.parent.parent
    for name in ("zhiyimail-core.exe", "zhiyimail-core"):
        cand = repo_root / "target" / "release" / name
        if cand.is_file():
            return str(cand.resolve())
    raise FileNotFoundError(
        "zhiyimail-core is not installed. Run `cargo install zhiyimail-core` or `cargo build --release`."
    )
