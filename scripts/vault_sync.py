#!/usr/bin/env python3
"""Sincroniza el inventario de packwiz con el vault de Obsidian.

El packwiz es la fuente de verdad de los mods. Este script:

- lee ``main`` y el working tree del repo de packwiz;
- lee las notas de mods del servidor indicado del vault;
- empareja mods con notas por ``slug_packwiz``, nombre normalizado o URL;
- comprueba el estado (Elegido/Candidato/Pendiente/Rechazado) contra ``main``;
- comprueba si la configuración documentada está en ``config/``;
- regenera ``Servidores/<servidor>/Packwiz.md``.

Por defecto no modifica ninguna nota. ``--link-notes`` sólo rellena un
``slug_packwiz`` vacío cuando el emparejamiento es inequívoco.

Uso:
    python3 scripts/vault_sync.py
    python3 scripts/vault_sync.py --dry-run
    python3 scripts/vault_sync.py --check
    python3 scripts/vault_sync.py --link-notes
    python3 scripts/vault_sync.py --strict --check
    python3 scripts/vault_sync.py --server "Verano 2026"
    python3 scripts/vault_sync.py --server "Verano 2026" --check
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PLACEHOLDER = "Pega aquí los ajustes clave"
DEFAULT_SERVER = "Navidad 2026"
CONFIG_PENDING = "Pendiente"
CONFIG_DONE = "Implementado"
CONFIG_NA = "No aplica"
VALID_CONFIG = {CONFIG_PENDING, CONFIG_DONE, CONFIG_NA}
VALID_STATES = {"Pendiente", "Candidato", "Elegido", "Rechazado"}

REPO_PATH = "/home/badkidpmg/Proyectos/Verticamigos"
DESKTOP_INSTANCE_PATH = "/home/badkidpmg/.local/share/PrismLauncher/instances/Verticamigos test local"
LAPTOP_INSTANCE_PATH = "/home/badkidpmg/.local/share/ElyPrismLauncher/instances/Verticamigos base local"

# Configs documentadas que no se verifican automáticamente.
# Mantener sincronizado con AGENTS.md > "Excepciones de configuración".
CONFIG_EXCEPTIONS = {
    "yosbr": "options.txt cambia con el cliente; se ignora la verificación",
    "emi": "emi.css no es JSON/TOML; se ignora la verificación",
}

# Perfiles por servidor. El repo por defecto de cada servidor se usa cuando no
# se pasa --repo; las rutas de entorno y los comandos se muestran en Packwiz.md.
SERVER_PROFILES: dict[str, dict[str, Any]] = {
    "Navidad 2026": {
        "repo": REPO_PATH,
        "desktop": DESKTOP_INSTANCE_PATH,
        "laptop": LAPTOP_INSTANCE_PATH,
        "sync_commands": [
            f"cd {REPO_PATH}",
            "python3 scripts/vault_sync.py",
            "python3 scripts/vault_sync.py --check",
        ],
    },
    "Verano 2026": {
        "repo": "/home/badkidpmg/Proyectos/Cobble-migos",
        "desktop": "/home/badkidpmg/.local/share/PrismLauncher/instances/Cobble-migos",
        "laptop": "No aplica (una sola instancia de escritorio)",
        "sync_commands": [
            f"cd {REPO_PATH}",
            'python3 scripts/vault_sync.py --server "Verano 2026"',
            'python3 scripts/vault_sync.py --server "Verano 2026" --check',
        ],
    },
}


def server_profile(server: str) -> dict[str, Any]:
    return SERVER_PROFILES.get(server, SERVER_PROFILES[DEFAULT_SERVER])


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------


def norm(value: str) -> str:
    """Normaliza un texto para comparar nombres de mods."""
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = value.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def parse_frontmatter(text: str) -> dict[str, str]:
    """Parser suficiente para el frontmatter plano del vault."""
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end < 0:
        return {}
    result: dict[str, str] = {}
    for line in text[4:end].splitlines():
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if not match:
            continue
        key, value = match.group(1), scalar(match.group(2))
        result[key] = value
    return result


def frontmatter_bounds(text: str) -> tuple[int, int] | None:
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end < 0:
        return None
    return 4, end


def set_frontmatter_scalar(text: str, key: str, value: str) -> str:
    """Cambia una clave escalar del frontmatter sin duplicarla."""
    bounds = frontmatter_bounds(text)
    if bounds is None:
        raise ValueError("la nota no tiene frontmatter")
    start, end = bounds
    lines = text[start:end].split("\n")
    key_re = re.compile(rf"^{re.escape(key)}\s*:\s*(.*)$")
    has_key = any(key_re.match(line) for line in lines)
    out: list[str] = []
    replaced = False
    for line in lines:
        if key_re.match(line):
            out.append(f"{key}: {value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.insert(0, f"{key}: {value}")
    return text[:start] + "\n".join(out) + text[end:]


def md(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def wikilink(name: str) -> str:
    return f"[[{md(name)}]]"


# ---------------------------------------------------------------------------
# Git y packwiz
# ---------------------------------------------------------------------------


def run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise SystemExit(
            f"Error de git: git -C {repo} {' '.join(args)}\n{proc.stderr.strip()}"
        )
    return proc


def git_text(repo: Path, *args: str) -> str:
    return run_git(repo, *args).stdout


@dataclass
class Mod:
    slug: str
    data: dict[str, Any]
    in_main: bool = False
    in_worktree: bool = False

    @property
    def name(self) -> str:
        return str(self.data.get("name") or self.slug)

    @property
    def side(self) -> str:
        return str(self.data.get("side") or "both")

    @property
    def filename(self) -> str:
        return str(self.data.get("filename") or "")

    @property
    def version(self) -> str:
        return str(self.data.get("version") or "")

    @property
    def update(self) -> dict[str, Any]:
        update = self.data.get("update")
        return update if isinstance(update, dict) else {}

    @property
    def source(self) -> str:
        update = self.update
        if "modrinth" in update:
            return "Modrinth"
        if "github" in update:
            return "GitHub"
        if "curseforge" in update:
            return "CurseForge"
        return "URL"

    @property
    def url(self) -> str | None:
        update = self.update
        if "modrinth" in update:
            return f"https://modrinth.com/mod/{self.slug}"
        if "github" in update:
            github = update.get("github") or {}
            slug = github.get("slug") if isinstance(github, dict) else None
            return f"https://github.com/{slug or self.slug}"
        if "curseforge" in update:
            return f"https://www.curseforge.com/minecraft/mc-mods/{self.slug}"
        download = self.data.get("download")
        if isinstance(download, dict) and download.get("url"):
            return str(download["url"])
        return None

    @property
    def location(self) -> str:
        if self.in_main and self.in_worktree:
            return "main"
        if self.in_main:
            return "main (no en el working tree)"
        if self.in_worktree:
            return "working tree (fuera de main)"
        return "fuera del checkout"


def load_toml_file(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def load_packwiz(repo: Path) -> tuple[dict[str, Any], dict[str, Mod]]:
    pack_path = repo / "pack.toml"
    if not pack_path.exists():
        raise SystemExit(f"No existe {pack_path}")
    pack = load_toml_file(pack_path)

    main_files = git_text(repo, "ls-tree", "-r", "--name-only", "main", "--", "mods").splitlines()
    main_slugs = sorted(
        Path(path).name[:-8] for path in main_files if path.endswith(".pw.toml")
    )

    mods: dict[str, Mod] = {}
    for slug in main_slugs:
        raw = git_text(repo, "show", f"main:mods/{slug}.pw.toml")
        mods[slug] = Mod(slug, tomllib.loads(raw), in_main=True)

    work_files = sorted((repo / "mods").glob("*.pw.toml"))
    for path in work_files:
        slug = path.name[:-8]
        data = load_toml_file(path)
        if slug in mods:
            mods[slug].in_worktree = True
        else:
            mods[slug] = Mod(slug, data, in_worktree=True)

    return pack, mods


def load_configs_from_git(repo: Path, rev: str) -> dict[str, Any]:
    paths = [
        path
        for path in git_text(repo, "ls-tree", "-r", "--name-only", rev, "--", "config").splitlines()
        if path and path.endswith((".json", ".toml", ".properties"))
    ]
    configs: dict[str, Any] = {}
    for path in paths:
        raw = git_text(repo, "show", f"{rev}:{path}")
        data = parse_config_text(path, raw)
        if data is not None:
            configs[path] = data
    return configs


def load_configs_from_worktree(repo: Path) -> dict[str, Any]:
    configs: dict[str, Any] = {}
    root = repo / "config"
    if not root.is_dir():
        return configs
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo).as_posix()
        if not rel.endswith((".json", ".toml", ".properties")):
            continue
        try:
            data = parse_config_text(rel, path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if data is not None:
            configs[rel] = data
    return configs


def strip_jsonc(text: str) -> str:
    """Quita comentarios // y /* */ fuera de strings y comas finales."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    escape = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def parse_properties_text(text: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    logical_lines: list[str] = []
    pending = ""
    for raw in text.splitlines():
        line = pending + raw
        if line.endswith("\\") and not line.endswith("\\\\"):
            pending = line[:-1]
            continue
        pending = ""
        logical_lines.append(line)
    if pending:
        logical_lines.append(pending)
    for line in logical_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "!")):
            continue
        sep = "=" if "=" in stripped else ":" if ":" in stripped else None
        if sep is None:
            continue
        key, value = stripped.split(sep, 1)
        key = key.strip()
        value = value.strip()
        low = value.lower()
        if low in {"true", "false"}:
            parsed: Any = low == "true"
        else:
            parsed = value
        data[key] = parsed
    return data


def parse_config_text(path: str, text: str) -> Any:
    if path.endswith(".json"):
        try:
            return json.loads(text)
        except Exception:
            try:
                return json.loads(strip_jsonc(text))
            except Exception:
                return None
    if path.endswith(".toml"):
        try:
            return tomllib.loads(text)
        except Exception:
            try:
                return parse_properties_text(text)
            except Exception:
                return None
    if path.endswith(".properties"):
        try:
            return parse_properties_text(text)
        except Exception:
            return None
    return None


def is_subset(needle: Any, haystack: Any) -> bool:
    if isinstance(needle, dict):
        if not isinstance(haystack, dict):
            return False
        return all(key in haystack and is_subset(value, haystack[key]) for key, value in needle.items())
    if isinstance(needle, list):
        if not isinstance(haystack, list) or len(needle) != len(haystack):
            return False
        return all(is_subset(a, b) for a, b in zip(needle, haystack))
    if isinstance(needle, float) or isinstance(haystack, float):
        try:
            return math.isclose(float(needle), float(haystack), rel_tol=1e-9, abs_tol=1e-9)
        except (TypeError, ValueError):
            return False
    return needle == haystack


# ---------------------------------------------------------------------------
# Notas del vault
# ---------------------------------------------------------------------------


@dataclass
class Note:
    path: Path
    name: str
    fm: dict[str, str]
    text: str
    config_status: str = CONFIG_NA
    config_reason: str = ""
    matched_slugs: list[str] = field(default_factory=list)
    stale_slug: bool = False

    @property
    def state(self) -> str:
        return self.fm.get("estado", "")

    @property
    def slug(self) -> str:
        return self.fm.get("slug_packwiz", "")

    @property
    def config_explicit(self) -> str:
        return self.fm.get("config_estado", "")


def load_notes(notes_dir: Path) -> list[Note]:
    if not notes_dir.is_dir():
        raise SystemExit(f"No existe la carpeta de notas: {notes_dir}")
    notes: list[Note] = []
    for path in sorted(notes_dir.glob("*.md")):
        if path.name.startswith("."):
            continue
        text = path.read_text(encoding="utf-8")
        fm = parse_frontmatter(text)
        if fm.get("tipo") not in (None, "", "mod"):
            continue
        notes.append(Note(path=path, name=path.stem, fm=fm, text=text))
    return notes


def config_section(text: str) -> str:
    match = re.search(
        r"^## Configuración necesaria.*?$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    return match.group(1) if match else ""


def extract_documented_config(section: str) -> tuple[list[Any], bool]:
    parsed: list[Any] = []
    unparsed_block = False
    for info, block in re.findall(r"```([^\n]*)\n(.*?)```", section, re.DOTALL):
        if not block.strip() or PLACEHOLDER in block:
            continue
        data: Any = None
        try:
            data = json.loads(block)
        except Exception:
            try:
                data = tomllib.loads(block)
            except Exception:
                if info.strip().lower() in {"properties", "conf", "cfg", "toml"}:
                    try:
                        data = parse_properties_text(block)
                    except Exception:
                        data = None
        if data is None:
            unparsed_block = True
            continue
        if data not in ({}, [], None, ""):
            parsed.append(data)

    prose = re.sub(r"```.*?```", "", section, flags=re.DOTALL)
    prose = "\n".join(line for line in prose.splitlines() if PLACEHOLDER not in line).strip()
    return parsed, bool(prose) or unparsed_block


def normalize_config_status(value: str) -> str:
    normalized = norm(value)
    if normalized in {"implementado", "implemented", "done"}:
        return CONFIG_DONE
    if normalized in {"pendiente", "pending", "manual"}:
        return CONFIG_PENDING
    if normalized in {"noaplica", "noaplicable", "na", "no", "notapplicable"}:
        return CONFIG_NA
    return ""


def annotate_config(
    note: Note,
    main_configs: dict[str, Any],
    work_configs: dict[str, Any],
) -> None:
    slug = note.slug.strip().strip('"').strip("'").lower()
    if slug in CONFIG_EXCEPTIONS:
        explicit = normalize_config_status(note.config_explicit)
        if explicit == CONFIG_PENDING:
            note.config_status = CONFIG_PENDING
            note.config_reason = "config manual; no verificable automáticamente"
        elif explicit == CONFIG_NA:
            note.config_status = CONFIG_NA
            note.config_reason = "no aplica"
        else:
            note.config_status = CONFIG_DONE
            note.config_reason = f"excepción: {CONFIG_EXCEPTIONS[slug]}"
        return

    parsed, manual = extract_documented_config(config_section(note.text))
    inferred = CONFIG_NA
    reason = "sin configuración documentada"

    if parsed or manual:
        inferred = CONFIG_PENDING
        reason = "config manual; no verificable automáticamente" if not parsed else "sin archivo coincidente en `config/`"

        matched_main = [
            path
            for path, data in main_configs.items()
            if any(is_subset(block, data) for block in parsed)
        ]
        if matched_main:
            inferred = CONFIG_DONE
            reason = f"coincide con `{matched_main[0]}` en main"
        elif parsed:
            matched_work = [
                path
                for path, data in work_configs.items()
                if any(is_subset(block, data) for block in parsed)
            ]
            if matched_work:
                inferred = CONFIG_DONE
                reason = f"aplicado en working tree (`{matched_work[0]}`), no en main"

    explicit = normalize_config_status(note.config_explicit)
    if explicit:
        note.config_status = explicit
        if explicit == CONFIG_DONE and inferred != CONFIG_DONE:
            note.config_reason = "marcado como Implementado; no se encontró coincidencia automática"
        elif explicit == CONFIG_PENDING and inferred == CONFIG_DONE:
            note.config_reason = "marcado como Pendiente; coincide con config en main"
        elif explicit == CONFIG_NA:
            note.config_reason = "no aplica"
        else:
            note.config_reason = reason
    else:
        note.config_status = inferred
        note.config_reason = reason


def note_url_tokens(note: Note) -> set[tuple[str, str]]:
    url = note.fm.get("url", "")
    tokens: set[tuple[str, str]] = set()
    if not url:
        return tokens
    match = re.search(r"modrinth\.com/(?:mod|plugin|datapack)/([^/?#]+)", url, re.IGNORECASE)
    if match:
        tokens.add(("modrinth", match.group(1).lower()))
    match = re.search(r"github\.com/([^/?#]+/[^/?#]+)", url, re.IGNORECASE)
    if match:
        tokens.add(("github", match.group(1).removesuffix(".git").rstrip("/").lower()))
    match = re.search(
        r"curseforge\.com/minecraft/(?:mc-mods|mods)/([^/?#]+)", url, re.IGNORECASE
    )
    if match:
        tokens.add(("curseforge", match.group(1).lower()))
    return tokens


def mod_url_tokens(mod: Mod) -> set[tuple[str, str]]:
    tokens: set[tuple[str, str]] = set()
    update = mod.update
    if "modrinth" in update:
        modrinth = update.get("modrinth") or {}
        if isinstance(modrinth, dict) and modrinth.get("mod-id"):
            tokens.add(("modrinth", str(modrinth["mod-id"]).lower()))
        tokens.add(("modrinth", mod.slug.lower()))
    if "github" in update:
        github = update.get("github") or {}
        if isinstance(github, dict) and github.get("slug"):
            tokens.add(("github", str(github["slug"]).lower()))
        tokens.add(("github", mod.slug.lower()))
    if "curseforge" in update:
        curseforge = update.get("curseforge") or {}
        if isinstance(curseforge, dict):
            for key in ("project-id", "slug"):
                if curseforge.get(key):
                    tokens.add(("curseforge", str(curseforge[key]).lower()))
        tokens.add(("curseforge", mod.slug.lower()))
    return tokens


def names_match(note_name: str, mod: Mod) -> bool:
    note_norm = norm(note_name)
    if not note_norm:
        return False
    for candidate in (norm(mod.slug), norm(mod.name)):
        if not candidate:
            continue
        if note_norm == candidate:
            return True
        if len(note_norm) >= 5 and len(candidate) >= 5:
            if note_norm.startswith(candidate) or candidate.startswith(note_norm):
                return True
    return False


def match_notes(
    notes: list[Note], mods: dict[str, Mod]
) -> tuple[dict[str, str], dict[str, list[str]], dict[str, list[str]]]:
    """Devuelve (nota->slug resuelto, mod->notas, nota->candidatos)."""
    candidates: dict[str, list[str]] = {}
    for note in notes:
        if note.slug:
            if note.slug in mods:
                candidates[note.name] = [note.slug]
            else:
                note.stale_slug = True
            continue

        found = [
            mod.slug
            for mod in mods.values()
            if names_match(note.name, mod) or (note_url_tokens(note) & mod_url_tokens(mod))
        ]
        if found:
            candidates[note.name] = sorted(set(found))

    mod_to_notes: dict[str, list[str]] = {}
    for note_name, slugs in candidates.items():
        for slug in slugs:
            mod_to_notes.setdefault(slug, []).append(note_name)

    resolved: dict[str, str] = {}
    for note in notes:
        note.matched_slugs = []
        slugs = candidates.get(note.name, [])
        if len(slugs) != 1:
            continue
        slug = slugs[0]
        if len(mod_to_notes.get(slug, [])) != 1:
            continue
        note.matched_slugs = [slug]
        resolved[note.name] = slug

    return resolved, mod_to_notes, candidates


def propose_links(
    notes: list[Note],
    candidates: dict[str, list[str]],
    mod_to_notes: dict[str, list[str]],
) -> list[tuple[Note, str]]:
    proposals: list[tuple[Note, str]] = []
    for note in notes:
        if note.slug or note.state == "Rechazado":
            continue
        slugs = candidates.get(note.name, [])
        if len(slugs) != 1:
            continue
        slug = slugs[0]
        if mod_to_notes.get(slug) != [note.name]:
            continue
        proposals.append((note, slug))
    return proposals


# ---------------------------------------------------------------------------
# Informe
# ---------------------------------------------------------------------------


@dataclass
class Report:
    hard_errors: list[str] = field(default_factory=list)
    strict_errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)
    config_pending: list[tuple[Note, str]] = field(default_factory=list)
    no_note_mods: list[Mod] = field(default_factory=list)
    stale_notes: list[Note] = field(default_factory=list)
    work_added: list[Mod] = field(default_factory=list)
    work_removed: list[Mod] = field(default_factory=list)
    candidate_notes: list[Note] = field(default_factory=list)
    ambiguous_notes: list[tuple[Note, list[str]]] = field(default_factory=list)

    def error(self, message: str) -> None:
        if message not in self.hard_errors:
            self.hard_errors.append(message)

    def strict_error(self, message: str) -> None:
        if message not in self.strict_errors:
            self.strict_errors.append(message)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def info(self, message: str) -> None:
        if message not in self.infos:
            self.infos.append(message)


def build_report(
    notes: list[Note],
    mods: dict[str, Mod],
    resolved: dict[str, str],
    mod_to_notes: dict[str, list[str]],
    candidates: dict[str, list[str]],
    strict: bool,
) -> Report:
    report = Report()
    note_by_name = {note.name: note for note in notes}
    mod_to_note: dict[str, Note] = {}
    for note_name, slug in resolved.items():
        note = note_by_name[note_name]
        mod_to_note[slug] = note

    for slug, mod in sorted(mods.items()):
        if mod.in_main and not mod.in_worktree:
            report.work_removed.append(mod)
        if mod.in_worktree and not mod.in_main:
            report.work_added.append(mod)
        if not mod.in_main and not mod.in_worktree:
            continue

        note = mod_to_note.get(slug)
        if note is None:
            if mod.in_main:
                report.no_note_mods.append(mod)
            else:
                report.info(f"`{slug}` está en pruebas y no tiene nota.")
            continue

        state = note.state
        if state == "Elegido":
            if not mod.in_main:
                report.error(
                    f"{wikilink(note.name)} está Elegido pero `{slug}` no está en main "
                    f"({mod.location})."
                )
        elif state == "Candidato":
            if mod.in_main:
                report.error(
                    f"{wikilink(note.name)} está Candidato pero `{slug}` está en main. "
                    "Muévelo a una rama de prueba o cámbialo a Elegido."
                )
            else:
                report.candidate_notes.append(note)
        elif state in {"Pendiente", "Rechazado"}:
            if mod.in_main:
                report.error(
                    f"{wikilink(note.name)} está {state} pero `{slug}` está en main."
                )
            elif mod.in_worktree:
                report.warn(
                    f"{wikilink(note.name)} está {state} pero `{slug}` está en el working tree; "
                    "si se está probando, debería ser Candidato."
                )
        elif state:
            report.warn(f"{wikilink(note.name)} tiene un estado desconocido: `{state}`.")
        else:
            report.warn(f"{wikilink(note.name)} no tiene `estado`.")

    for note in notes:
        if note.state == "Elegido" and not note.matched_slugs:
            report.error(
                f"{wikilink(note.name)} está Elegido pero no se encontró su mod en main."
            )
        elif note.state == "Candidato":
            if note not in report.candidate_notes:
                report.candidate_notes.append(note)
        elif note.state == "Pendiente":
            pass
        elif note.state == "Rechazado":
            pass
        elif note.state and note.state not in VALID_STATES:
            report.warn(f"{wikilink(note.name)} tiene un estado desconocido: `{note.state}`.")

        if note.stale_slug and note.state != "Candidato":
            report.stale_notes.append(note)
            if note.state == "Elegido":
                report.error(
                    f"{wikilink(note.name)} tiene `slug_packwiz: {note.slug}`, "
                    "pero ese mod no está instalado."
                )

        if note.config_explicit and not normalize_config_status(note.config_explicit):
            report.warn(
                f"{wikilink(note.name)} tiene un `config_estado` no válido: "
                f"`{note.config_explicit}` (usa Pendiente, Implementado o No aplica)."
            )

        note_candidates = candidates.get(note.name, [])
        if note.name not in resolved and len(note_candidates) > 1:
            report.ambiguous_notes.append((note, note_candidates))
            if note.state == "Elegido":
                report.error(
                    f"{wikilink(note.name)} está Elegido pero varios mods coinciden: "
                    + ", ".join(f"`{slug}`" for slug in note_candidates)
                    + "."
                )
            else:
                report.warn(
                    f"{wikilink(note.name)} coincide con varios mods; asigna `slug_packwiz`."
                )

        if note.config_status == CONFIG_PENDING and note.state != "Rechazado":
            report.config_pending.append((note, note.config_reason))
            if note.state in {"Elegido", "Candidato"}:
                if strict:
                    report.strict_error(
                        f"{wikilink(note.name)} tiene config pendiente: {note.config_reason}."
                    )
                else:
                    report.warn(
                        f"{wikilink(note.name)} tiene config pendiente: {note.config_reason}."
                    )
        elif note.config_status == CONFIG_DONE and note.config_explicit:
            if "no se encontró coincidencia" in note.config_reason:
                report.warn(
                    f"{wikilink(note.name)} está marcado como Implementado, "
                    "pero no se encontró una config coincidente."
                )

    report.work_added.sort(key=lambda mod: (norm(mod.name), mod.slug))
    report.work_removed.sort(key=lambda mod: (norm(mod.name), mod.slug))
    report.no_note_mods.sort(key=lambda mod: (norm(mod.name), mod.slug))
    report.stale_notes.sort(key=lambda note: (norm(note.name), note.name))
    report.candidate_notes.sort(key=lambda note: (norm(note.name), note.name))
    report.ambiguous_notes.sort(key=lambda pair: (norm(pair[0].name), pair[0].name))
    report.config_pending.sort(key=lambda pair: (norm(pair[0].name), pair[0].name))
    return report


# ---------------------------------------------------------------------------
# Nota generada
# ---------------------------------------------------------------------------


def render_note(
    pack: dict[str, Any],
    mods: dict[str, Mod],
    notes: list[Note],
    resolved: dict[str, str],
    report: Report,
    server: str,
) -> str:
    profile = server_profile(server)
    note_by_name = {note.name: note for note in notes}
    mod_to_note: dict[str, Note] = {
        slug: note_by_name[note_name] for note_name, slug in resolved.items()
    }
    main_mods = sorted(
        (mod for mod in mods.values() if mod.in_main), key=lambda mod: (norm(mod.name), mod.slug)
    )
    work_added = report.work_added
    versions = pack.get("versions") or {}
    pack_name = str(pack.get("name") or "Pack")

    lines: list[str] = []
    lines.append("---")
    lines.append("tipo: indice")
    lines.append("servidores:")
    lines.append(f"  - {server.replace(' ', '')}")
    lines.append("---")
    lines.append("")
    lines.append(f"# Inventario de Packwiz — {pack_name}")
    lines.append("")
    lines.append(
        "> [!info] Nota generada por `scripts/vault_sync.py`."
    )
    lines.append(
        "> No la edites a mano: cambia las notas de mods o el pack y vuelve a ejecutar el script."
    )
    lines.append("")

    if report.hard_errors:
        lines.append(f"> [!danger] {len(report.hard_errors)} inconsistencia(s) de estado")
        for message in report.hard_errors:
            lines.append(f"> - {message}")
        lines.append("")

    if report.config_pending:
        lines.append(f"> [!warning] {len(report.config_pending)} config(s) pendiente(s)")
        for note, reason in report.config_pending:
            lines.append(
                f"> - {wikilink(note.name)} ({note.state or 'sin estado'}): {reason}"
            )
        lines.append("")

    if report.ambiguous_notes:
        lines.append(f"> [!note] {len(report.ambiguous_notes)} nota(s) con emparejamiento ambiguo")
        for note, slugs in report.ambiguous_notes:
            lines.append(
                f"> - {wikilink(note.name)}: " + ", ".join(f"`{slug}`" for slug in slugs)
            )
        lines.append("")

    lines.append("## Resumen")
    lines.append("")
    lines.append("| Dato | Valor |")
    lines.append("| --- | --- |")
    lines.append(f"| Pack | {md(pack_name)} |")
    lines.append(f"| Minecraft | {md(versions.get('minecraft', '—'))} |")
    lines.append(f"| Fabric | {md(versions.get('fabric', '—'))} |")
    lines.append(f"| Mods en `main` | {len(main_mods)} |")
    lines.append(f"| Mods en pruebas (working tree) | {len(work_added)} |")
    lines.append(f"| Notas de mods | {len(notes)} |")
    lines.append(f"| Configs pendientes | {len(report.config_pending)} |")
    lines.append(f"| Inconsistencias | {len(report.hard_errors)} |")
    lines.append("")

    lines.append("## Entornos")
    lines.append("")
    lines.append("| Entorno | Ruta |")
    lines.append("| --- | --- |")
    lines.append(f"| Repo packwiz | `{profile['repo']}` |")
    lines.append(f"| Escritorio (PrismLauncher) | `{profile['desktop']}` |")
    lines.append(f"| Portátil (ElyPrismLauncher) | `{profile['laptop']}` |")
    lines.append("")

    state_counts: dict[str, int] = {}
    for note in notes:
        state_counts[note.state or "sin estado"] = state_counts.get(note.state or "sin estado", 0) + 1
    lines.append("## Estados de las notas")
    lines.append("")
    lines.append("| Estado | Notas |")
    lines.append("| --- | ---: |")
    for state in ("Elegido", "Candidato", "Pendiente", "Rechazado", "sin estado"):
        if state in state_counts:
            lines.append(f"| {state} | {state_counts[state]} |")
    lines.append("")

    lines.append("## Mods en `main`")
    lines.append("")
    if not main_mods:
        lines.append("No hay mods en `main`.")
    else:
        lines.append("| Mod | Nota | Estado | Config | Lado | Fuente | Archivo |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for mod in main_mods:
            note = mod_to_note.get(mod.slug)
            name = md(mod.name)
            if mod.url:
                name = f"[{name}]({mod.url})"
            note_cell = wikilink(note.name) if note else "—"
            state_cell = md(note.state) if note and note.state else "—"
            config_cell = md(note.config_status) if note else "—"
            filename = md(mod.filename) if mod.filename else "—"
            lines.append(
                f"| {name} | {note_cell} | {state_cell} | {config_cell} | "
                f"{md(mod.side)} | {md(mod.source)} | {filename} |"
            )
    lines.append("")

    lines.append("## Mods en pruebas")
    lines.append("")
    if work_added:
        lines.append("Estos mods están en el working tree pero no en `main`.")
        lines.append("")
        lines.append("| Mod | Nota | Estado | Config | Lado | Fuente | Archivo |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for mod in work_added:
            note = mod_to_note.get(mod.slug)
            name = md(mod.name)
            if mod.url:
                name = f"[{name}]({mod.url})"
            note_cell = wikilink(note.name) if note else "—"
            state_cell = md(note.state) if note and note.state else "—"
            config_cell = md(note.config_status) if note else "—"
            filename = md(mod.filename) if mod.filename else "—"
            lines.append(
                f"| {name} | {note_cell} | {state_cell} | {config_cell} | "
                f"{md(mod.side)} | {md(mod.source)} | {filename} |"
            )
        lines.append("")
    else:
        lines.append("No hay mods en pruebas en el checkout actual.")
        lines.append("")

    work_added_slugs = {mod.slug for mod in work_added}
    extra_candidates = [
        note
        for note in report.candidate_notes
        if not (note.matched_slugs and note.matched_slugs[0] in work_added_slugs)
    ]
    if extra_candidates:
        lines.append("### Candidatos fuera de `main`")
        lines.append("")
        lines.append(
            "No están en el checkout actual; pueden estar en otra rama `test/*` "
            "o pendientes de instalar."
        )
        lines.append("")
        lines.append("| Nota | Slug | Dónde está | Config |")
        lines.append("| --- | --- | --- | --- |")
        for note in extra_candidates:
            if note.matched_slugs:
                mod = mods[note.matched_slugs[0]]
                location = mod.location
            elif note.slug:
                location = "sin mod en el checkout actual (posible rama test/*)"
            else:
                location = "sin mod en el checkout actual"
            lines.append(
                f"| {wikilink(note.name)} | {md(note.slug) if note.slug else '—'} | "
                f"{md(location)} | {md(note.config_status)} |"
            )
        lines.append("")

    lines.append("## Configs pendientes")
    lines.append("")
    if not report.config_pending:
        lines.append("Ninguna.")
    else:
        lines.append("| Nota | Estado | Detalle |")
        lines.append("| --- | --- | --- |")
        for note, reason in report.config_pending:
            lines.append(
                f"| {wikilink(note.name)} | {md(note.state) if note.state else '—'} | {md(reason)} |"
            )
    lines.append("")

    lines.append("## Mods en `main` sin nota")
    lines.append("")
    if not report.no_note_mods:
        lines.append("Todos los mods de `main` tienen nota.")
    else:
        lines.append(
            "Las librerías y addons normalmente no necesitan nota. "
            "Si alguno sí, créala con `Plantillas/mod.md`."
        )
        lines.append("")
        lines.append("| Mod | Slug | Lado | Fuente | Archivo |")
        lines.append("| --- | --- | --- | --- | --- |")
        for mod in report.no_note_mods:
            filename = md(mod.filename) if mod.filename else "—"
            lines.append(
                f"| {md(mod.name)} | `{md(mod.slug)}` | {md(mod.side)} | "
                f"{md(mod.source)} | {filename} |"
            )
    lines.append("")

    lines.append("## Slugs que ya no están instalados")
    lines.append("")
    if not report.stale_notes:
        lines.append("Ninguno.")
    else:
        lines.append("Son notas históricas o pendientes; no se borran automáticamente.")
        lines.append("")
        lines.append("| Nota | Estado | Slug |")
        lines.append("| --- | --- | --- |")
        for note in report.stale_notes:
            lines.append(
                f"| {wikilink(note.name)} | {md(note.state) if note.state else '—'} | "
                f"`{md(note.slug)}` |"
            )
    lines.append("")

    if report.work_removed:
        lines.append("## Mods en `main` ausentes del working tree")
        lines.append("")
        lines.append("Hay una eliminación sin commitear. Revisa `git status` antes de commitear.")
        lines.append("")
        lines.append("| Mod | Slug | Lado |")
        lines.append("| --- | --- | --- |")
        for mod in report.work_removed:
            lines.append(f"| {md(mod.name)} | `{md(mod.slug)}` | {md(mod.side)} |")
        lines.append("")

    lines.append("## Cómo actualizar")
    lines.append("")
    lines.append("```bash")
    lines.extend(profile["sync_commands"])
    lines.append("```")
    lines.append("")
    lines.append(
        "`main` es el pack publicado: sólo debe contener mods en estado `Elegido`. "
        "Los `Candidato` se prueban en ramas `test/*`."
    )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def default_vault() -> Path:
    env = os.environ.get("OBSIDIAN_VAULT")
    if env:
        return Path(env).expanduser()
    return Path.home() / "Obsidian/Minecraft/Minecraft"


def prune_rejected_links(design_dir: Path, names: list[str]) -> dict[Path, str]:
    """Calcula los archivos de Diseño sin enlaces a notas Rechazado."""
    if not design_dir.is_dir() or not names:
        return {}
    patterns = [
        re.compile(
            rf"\[\[\s*{re.escape(name)}(?:\s*\\?[#|][^\]]*)?\s*\]\]",
            re.IGNORECASE,
        )
        for name in sorted(set(names))
        if name.strip()
    ]
    changes: dict[Path, str] = {}
    for path in sorted(design_dir.rglob("*.md")):
        original = path.read_text(encoding="utf-8")
        kept: list[str] = []
        changed = False
        for line in original.splitlines(keepends=True):
            updated = line
            for pattern in patterns:
                updated = pattern.sub("", updated)
            if updated == line:
                kept.append(line)
                continue
            changed = True
            content = re.sub(r"^\s*(?:[-*+]|\d+[.)])?\s*", "", updated).strip()
            if content:
                kept.append(updated)
        updated_text = "".join(kept)
        if changed and updated_text != original:
            changes[path] = updated_text
    return changes


def apply_links(proposals: list[tuple[Note, str]]) -> None:
    for note, slug in proposals:
        if note.slug:
            continue
        note.text = set_frontmatter_scalar(note.text, "slug_packwiz", f'"{slug}"')
        note.fm["slug_packwiz"] = slug
        note.path.write_text(note.text, encoding="utf-8")


def print_messages(report: Report) -> None:
    for message in report.hard_errors:
        print(f"ERROR: {message}", file=sys.stderr)
    for message in report.strict_errors:
        print(f"ERROR (strict): {message}", file=sys.stderr)
    for message in report.warnings:
        print(f"AVISO: {message}", file=sys.stderr)
    for message in report.infos:
        print(f"INFO: {message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Raíz del repo packwiz (por defecto, el repo del perfil de --server).",
    )
    parser.add_argument(
        "--vault",
        type=Path,
        default=default_vault(),
        help="Raíz del vault (por defecto $OBSIDIAN_VAULT).",
    )
    parser.add_argument(
        "--server",
        default=DEFAULT_SERVER,
        help=f"Carpeta de servidor dentro de Servidores/ (por defecto: {DEFAULT_SERVER}).",
    )
    parser.add_argument("--dry-run", action="store_true", help="No escribe nada; imprime la nota.")
    parser.add_argument("--check", action="store_true", help="Falla si la nota generada está desactualizada.")
    parser.add_argument(
        "--link-notes",
        action="store_true",
        help="Rellena slug_packwiz vacío cuando el emparejamiento es inequívoco.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="También falla si hay configs pendientes en Elegido/Candidato.",
    )
    args = parser.parse_args(argv)

    profile = server_profile(args.server)
    repo = (args.repo if args.repo is not None else Path(profile["repo"])).resolve()
    vault = args.vault.expanduser().resolve()
    notes_dir = vault / "Servidores" / args.server / "Mods"
    output_path = vault / "Servidores" / args.server / "Packwiz.md"

    if not (repo / ".git").exists():
        raise SystemExit(f"No es un repo git: {repo}")
    if run_git(repo, "rev-parse", "--verify", "main", check=False).returncode != 0:
        raise SystemExit("No existe la rama local `main` en el repo packwiz.")
    if not notes_dir.is_dir():
        raise SystemExit(f"No existe la carpeta de notas: {notes_dir}")

    pack, mods = load_packwiz(repo)
    main_configs = load_configs_from_git(repo, "main")
    work_configs = load_configs_from_worktree(repo)

    notes = load_notes(notes_dir)
    for note in notes:
        annotate_config(note, main_configs, work_configs)

    resolved, mod_to_notes, candidates = match_notes(notes, mods)
    proposals = propose_links(notes, candidates, mod_to_notes)

    if args.link_notes and proposals:
        if args.dry_run or args.check:
            print(f"Enlaces propuestos: {len(proposals)}")
            for note, slug in proposals:
                print(f"  {note.name} -> {slug}")
        else:
            apply_links(proposals)
            print(f"Enlazadas {len(proposals)} nota(s).")
            notes = load_notes(notes_dir)
            for note in notes:
                annotate_config(note, main_configs, work_configs)
            resolved, mod_to_notes, candidates = match_notes(notes, mods)
            proposals = propose_links(notes, candidates, mod_to_notes)

    design_dir = vault / "Servidores" / args.server / "Diseño"
    rejected_names = sorted({note.name for note in notes if note.state == "Rechazado"})
    design_changes = prune_rejected_links(design_dir, rejected_names)

    report = build_report(notes, mods, resolved, mod_to_notes, candidates, args.strict)
    content = render_note(pack, mods, notes, resolved, report, args.server)

    if args.check:
        existing = output_path.read_text(encoding="utf-8") if output_path.exists() else ""
        if existing != content:
            report.error(
                f"`{output_path.relative_to(vault)}` está desactualizado; "
                "ejecuta el script sin `--check`."
            )
        if proposals:
            report.warn(
                f"{len(proposals)} nota(s) con `slug_packwiz` vacío y emparejamiento único; "
                "puedes ejecutar `--link-notes`."
            )
        for path in design_changes:
            report.error(
                f"`{path.relative_to(vault)}` enlaza a un mod `Rechazado`; "
                "ejecuta el script sin `--check` para quitar el enlace."
            )

    if args.dry_run:
        for path in design_changes:
            report.info(
                f"Se quitarían enlaces a mods rechazados en `{path.relative_to(vault)}`."
            )
        print_messages(report)
        print("\n===== Packwiz.md (dry-run) =====\n")
        print(content)
    else:
        changed = False
        if not args.check:
            existing = output_path.read_text(encoding="utf-8") if output_path.exists() else None
            if existing != content:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(content, encoding="utf-8")
                changed = True
            for path, updated_text in design_changes.items():
                path.write_text(updated_text, encoding="utf-8")
            if design_changes:
                print(
                    f"Eliminados enlaces a mods rechazados en "
                    f"{len(design_changes)} archivo(s) de Diseño."
                )
        print_messages(report)
        if args.check:
            failures = len(report.hard_errors) + len(report.strict_errors)
            if failures:
                print(f"Check fallido: {failures} problema(s).", file=sys.stderr)
            else:
                print("Check correcto: inventario y estados coherentes.")
        else:
            print(("Actualizado" if changed else "Sin cambios") + f": {output_path}")
            print(
                f"{sum(1 for mod in mods.values() if mod.in_main)} mods en main, "
                f"{len(report.work_added)} en pruebas, "
                f"{len(report.config_pending)} config(s) pendiente(s)."
            )

    if report.hard_errors or report.strict_errors:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
