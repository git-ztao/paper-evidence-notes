#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fail-closed local preflight for the Skill submission directory.

This complements, but does not replace, `playground submit ... --dry-run`.
It rejects runtime .ris/.enw exports and every other unapproved Skill resource.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

ALLOWED_EXTENSIONS = {".md", ".txt", ".json", ".py", ".yaml", ".yml"}
MAX_FILES = 50
MAX_SINGLE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
FORBIDDEN_PARTS = {".git", "__pycache__", "outputs", "results", "node_modules", ".venv", "venv", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache"}


def check_frontmatter(path: Path, errors: list[str]) -> None:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        errors.append("SKILL.md must start with YAML frontmatter")
        return
    try:
        end = lines.index("---", 1)
    except ValueError:
        errors.append("SKILL.md frontmatter has no closing ---")
        return
    values: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            errors.append(f"Invalid frontmatter line: {line}")
            continue
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip().strip('"\'')
    if set(values) != {"name", "description"}:
        errors.append(f"Frontmatter keys must be exactly name/description; found {sorted(values)}")
    name = values.get("name", "")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) >= 64:
        errors.append("Skill name must be lowercase kebab-case and under 64 characters")
    if len(values.get("description", "")) < 20:
        errors.append("Skill description is missing concrete trigger contexts")


def check_github(root: Path, errors: list[str], warnings: list[str], online: bool) -> None:
    path = root / "GITHUB_URL.txt"
    if not path.is_file():
        warnings.append("GITHUB_URL.txt is absent; the optional GitHub bonus cannot be assessed")
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    url = lines[0].strip() if lines else ""
    if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./%-]+)?", url):
        errors.append("GITHUB_URL.txt first line must be an HTTPS GitHub repository or work-directory URL")
        return
    if online:
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Skill-Preflight/1.0"})
            with urllib.request.urlopen(request, timeout=20) as response:
                if response.status >= 400:
                    errors.append(f"GitHub URL returned HTTP {response.status}")
        except Exception as exc:
            errors.append(f"GitHub anonymous-access check failed: {type(exc).__name__}: {exc}")


def preflight(root: Path, online: bool = False) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if not root.is_dir() or root.is_symlink():
        return {"passed": False, "errors": [f"Invalid submission directory: {root}"], "warnings": []}
    all_paths = list(root.rglob("*"))
    for path in all_paths:
        rel = path.relative_to(root).as_posix()
        if any(part.casefold() in FORBIDDEN_PARTS for part in path.relative_to(root).parts):
            errors.append(f"Runtime/cache directory forbidden in Skill package: {rel}")
        if path.is_symlink():
            errors.append(f"Symbolic link forbidden: {rel}")
    files = [path for path in all_paths if path.is_file() and not path.is_symlink()]
    if len(files) > MAX_FILES:
        errors.append(f"Too many files: {len(files)} > {MAX_FILES}")
    total = 0
    inventories = []
    for path in sorted(files):
        rel = path.relative_to(root).as_posix()
        size = path.stat().st_size
        total += size
        inventories.append({"path": rel, "bytes": size})
        if any(part.casefold() in FORBIDDEN_PARTS for part in path.relative_to(root).parts):
            errors.append(f"Runtime/cache directory forbidden in Skill package: {rel}")
        if path.suffix.lower() not in ALLOWED_EXTENSIONS:
            errors.append(f"Unsupported Skill resource: {rel}; use only {sorted(ALLOWED_EXTENSIONS)}")
        if size > MAX_SINGLE_BYTES:
            errors.append(f"File exceeds 500 KB: {rel} ({size} bytes)")
        try:
            text = path.read_text(encoding="utf-8")
            if "\x00" in text:
                errors.append(f"NUL byte is not valid UTF-8 text resource: {rel}")
            if re.search(r"[A-Za-z]:[\\/]Users[\\/]|/home/[A-Za-z0-9_.-]+/", text):
                errors.append(f"Machine-specific private path found in portable Skill resource: {rel}")
        except UnicodeDecodeError:
            errors.append(f"Resource is not UTF-8 text: {rel}")
    if total > MAX_TOTAL_BYTES:
        errors.append(f"Total package exceeds 2 MB: {total} bytes")
    skill = root / "SKILL.md"
    if skill.is_file():
        check_frontmatter(skill, errors)
        text = skill.read_text(encoding="utf-8")
        for resource in sorted(set(re.findall(r"(?<![\w/])((?:scripts|references|examples)/[A-Za-z0-9_.-]+\.(?:py|md|json|txt|yaml|yml))", text))):
            if not (root / resource).is_file():
                errors.append(f"Referenced resource missing: {resource}")
    else:
        errors.append("SKILL.md missing from submission root")
    for script in root.glob("scripts/*.py"):
        try:
            compile(script.read_text(encoding="utf-8"), str(script), "exec")
        except SyntaxError as exc:
            errors.append(f"Python syntax error in {script.name}: {exc}")
    check_github(root, errors, warnings, online)
    return {
        "passed": not errors, "root": str(root), "file_count": len(files), "total_bytes": total,
        "limits": {"files": MAX_FILES, "single_bytes": MAX_SINGLE_BYTES, "total_bytes": MAX_TOTAL_BYTES},
        "files": inventories, "errors": sorted(set(errors)), "warnings": warnings,
        "note": "Local fail-closed package check only. Run the official playground dry-run before submission.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--report", help="optional JSON report path outside the Skill package")
    parser.add_argument("--check-github", action="store_true", help="also test anonymous HTTPS access")
    args = parser.parse_args()
    report = preflight(Path(args.root).resolve(), args.check_github)
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    sys.exit(main())
