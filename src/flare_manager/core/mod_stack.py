"""Mod stack = ordered overlay of mod directories (low -> high priority).

Flare loads mods in the order listed in mods.txt; entries lower on the list
win. A relative path is resolved by searching from the top layer down — the
first hit shadows the same path in lower layers. This is how
``empyrean_campaign`` builds on ``fantasycore``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flare_manager.core.flare_format import read_flare_text


class ModStackError(ValueError):
    """Raised when the resolved mod stack is inconsistent."""


def _norm_rel(rel_path: str) -> str:
    return Path(rel_path.strip().strip("/")).as_posix()


def parse_simple_kv(text: str) -> dict[str, list[str]]:
    """key=value lines without sections (settings.txt style), multi-valued."""
    result: dict[str, list[str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        result.setdefault(key.strip().lower(), []).append(value.strip())
    return result


@dataclass(frozen=True)
class ModLayer:
    name: str
    root: Path

    @property
    def settings(self) -> dict[str, list[str]]:
        settings_file = self.root / "settings.txt"
        if not settings_file.is_file():
            return {}
        return parse_simple_kv(read_flare_text(settings_file))


@dataclass(frozen=True)
class ResolvedFile:
    path: Path
    layer: ModLayer
    rel_path: str

    @property
    def provenance(self) -> str:
        return f"{self.layer.name}:{self.rel_path}"


class ModStack:
    def __init__(self, layers: list[ModLayer]) -> None:
        if not layers:
            raise ModStackError("Empty mod stack")
        self.layers: tuple[ModLayer, ...] = tuple(layers)

    @property
    def names(self) -> list[str]:
        return [layer.name for layer in self.layers]

    def resolve(self, rel_path: str) -> ResolvedFile | None:
        rel = _norm_rel(rel_path)
        for layer in reversed(self.layers):  # top layer wins
            candidate = layer.root / rel
            if candidate.is_file():
                return ResolvedFile(path=candidate, layer=layer, rel_path=rel)
        return None

    def resolve_path(self, rel_path: str) -> Path | None:
        resolved = self.resolve(rel_path)
        return resolved.path if resolved else None

    def read_text(self, rel_path: str) -> str:
        resolved = self.resolve(rel_path)
        if resolved is None:
            raise ModStackError(f"File not found in mod stack: {rel_path!r}")
        return read_flare_text(resolved.path)

    def iter_files(self, rel_dir: str) -> list[ResolvedFile]:
        """All files under rel_dir across layers, deduplicated by relative path."""
        rel_dir = _norm_rel(rel_dir)
        found: dict[str, ResolvedFile] = {}
        for layer in self.layers:  # low -> high, so higher layers overwrite
            base = layer.root / rel_dir
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(layer.root).as_posix()
                    found[rel] = ResolvedFile(path=path, layer=layer, rel_path=rel)
        return [found[key] for key in sorted(found)]

    def validate_requires(self) -> None:
        present = set(self.names)
        for layer in self.layers:
            for requirement in layer.settings.get("requires", []):
                required_name = requirement.split(":")[0].strip()
                if required_name and required_name not in present:
                    raise ModStackError(
                        f"Mod {layer.name!r} requires {required_name!r}, "
                        f"which is not in the stack: {self.names}"
                    )
