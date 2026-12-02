"""Read the organizer's two-paper corpus without treating wrappers as papers."""

import hashlib
import json
import os
from pathlib import Path
import re

import material as mt

ID_KEYS = ("source_id", "sourceId", "paper_id", "paperId", "document_id", "doc_id", "id", "doi")
TEXT_KEYS = ("text", "content", "paragraph_text", "body_text", "plain_text", "raw_text")
PARA_KEYS = ("paragraph_id", "paragraphId", "jats_id", "jatsId", "para_id", "paragraph_key", "paragraph", "paragraph_label", "id")
PAPER_GROUPS = ("papers", "articles", "sources", "documents", "entries", "records", "corpus")
SOURCE_KEYS = ("source_id", "sourceId", "paper_id", "paperId", "document_id", "doc_id", "source_doi", "paper_doi", "article_doi",
               "doi", "source", "paper", "document", "article")
ASSET_KEYS = ("file", "path", "material", "material_path", "material_file", "file_name", "filename", "source_file")


def word(value):
    return value.strip() if isinstance(value, str) else ""


def doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", word(value), flags=re.I).casefold()


def aliases(value, fields=ID_KEYS):
    if isinstance(value, dict):
        return [a for field in fields for a in aliases(value.get(field))]
    a = word(value)
    return [doi(a)] if a else []


def guess_groups(obj):
    if isinstance(obj, list):
        return [row for row in obj if isinstance(row, dict)]
    if not isinstance(obj, dict):
        return []
    for k in PAPER_GROUPS:
        rows = obj.get(k)
        if isinstance(rows, list):
            return guess_groups(rows)
        if isinstance(rows, dict):
            return [dict(value, _manifest_key=key) for key, value in rows.items() if isinstance(value, dict)]
    pairs = [dict(value, _manifest_key=key) for key, value in obj.items()
             if isinstance(value, dict) and any(k in value for k in ("doi", "title", "authors", "source_id"))]
    return pairs or ([obj] if any(k in obj for k in ("doi", "title", "authors")) else [])


def open_object(path, issues):
    try:
        raw = path.read_bytes()
        result = json.loads(raw.decode("utf-8-sig"))
        return result, hashlib.sha256(raw).hexdigest()
    except (ValueError, OSError) as exc:
        issues.append({"code": "asset_read_error", "asset": path.name, "detail": str(exc)})
        return None, None


def registered_assets(row):
    assets = []
    for k in ASSET_KEYS:
        a = word(row.get(k))
        if a:
            assets.append(Path(a).name)
    files = row.get("files", row.get("assets", []))
    for item in files.values() if isinstance(files, dict) else files if isinstance(files, list) else []:
        if isinstance(item, dict):
            assets.extend(registered_assets(item))
        elif word(item):
            assets.append(Path(item).name)
    return assets


def pick_text(row):
    return next((row[k] for k in TEXT_KEYS if isinstance(row.get(k), str) and row[k].strip()), None)


def paragraphs(obj, pointer="", inherited=(), section="", role="body"):
    """Yield source hints, paragraph id, exact field, path and section."""
    descend = {"abstract": "abstract", "references": "reference", "bibliography": "reference",
               "captions": "caption", "figures": "caption", "tables": "table",
               "figure_captions": "caption", "table_captions": "caption",
               "supplements": "supplement"}
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            yield from paragraphs(item, f"{pointer}/{idx}", inherited, section, role)
        return
    if not isinstance(obj, dict):
        return
    explicit = tuple(dict.fromkeys(aliases(obj, SOURCE_KEYS))) or inherited
    kind = word(obj.get("kind") or obj.get("type")).lower()
    for token in ("abstract", "reference", "caption", "table"):
        if token in kind:
            role = token
    section_value = obj.get("section_title", obj.get("section", obj.get("section_name", section)))
    if isinstance(section_value, dict):
        section_value = section_value.get("title", section_value.get("label", ""))
    if isinstance(section_value, list):
        section_value = " / ".join(word(k) for k in section_value if word(k))
    section = word(section_value) or section
    pid = next((word(obj.get(k)) for k in PARA_KEYS if word(obj.get(k))), "")
    locator = obj.get("locator", obj.get("location"))
    if (not pid or ("id" in obj and pid == obj["id"])) and isinstance(locator, dict):
        pid = next((word(locator.get(k)) for k in PARA_KEYS if word(locator.get(k))), pid)
    if pick_text(obj) and pid:
        key = next(k for k in TEXT_KEYS if isinstance(obj.get(k), str) and obj[k].strip())
        yield explicit, pid, obj[key], pointer + "/" + key, section, role
        return
    for k, v in obj.items():
        if k in {"metadata", "authors", "license", "bibliographic", "identifiers"}:
            continue
        if not isinstance(v, (list, dict)):
            continue
        child_section = section
        if k in {"sections", "sec", "subsections"}:
            child_section = word(obj.get("title")) or section
        yield from paragraphs(v, pointer + "/" + k.replace("~", "~0").replace("/", "~1"),
                              explicit, child_section, descend.get(k.lower(), role))


def load(root):
    """Prefer independent material assets; use aggregate only for explicitly assigned records."""
    root = Path(root).resolve()
    manifest_path = root / "corpus-manifest.json"
    if not manifest_path.is_file():
        return None
    issues = []
    manifest, manifest_hash = open_object(manifest_path, issues)
    rows = guess_groups(manifest)
    registry = {}
    identity = {}
    assets = {}
    for row in rows:
        sid = next((word(row.get(k)) for k in ID_KEYS if word(row.get(k))), word(row.get("_manifest_key")))
        if not sid or sid in registry:
            issues.append({"code": "identity_duplicate_or_missing", "source_id": sid})
            continue
        declared_doi = doi(row.get("doi"))
        if declared_doi and declared_doi in {v["doi"] for v in registry.values()}:
            issues.append({"code": "duplicate_paper_doi", "source_id": sid, "doi": declared_doi})
            continue
        source_hash = row.get("source_sha256", row.get("sha256", row.get("source_hash")))
        if isinstance(source_hash, dict):
            source_hash = source_hash.get("sha256")
        registry[sid] = {"doc": sid, "source_id": sid, "kind": "jats-index", "doi": declared_doi or None,
                         "title": row.get("title"), "authors": row.get("authors"),
                         "license": row.get("license", row.get("licence", row.get("license_url"))),
                         "declared_source_sha256": source_hash,
                         "manifest_sha256": manifest_hash, "assets": {}, "blocks": 0, "notes": []}
        for a in set(aliases(row) + aliases(row.get("_manifest_key")) + aliases(sid)):
            identity.setdefault(a, set()).add(sid)
        for a in registered_assets(row):
            assets.setdefault(a, set()).add(sid)
    if len(registry) < 2:
        issues.append({"code": "less_than_two_independent_papers", "count": len(registry)})
    for sid, row in registry.items():
        absent = [k for k in ("doi", "title", "authors", "license", "declared_source_sha256") if not row[k]]
        if absent:
            issues.append({"code": "source_metadata_incomplete", "source_id": sid, "fields": absent})

    files = set(assets) | {"primary-material.json", "secondary-material.json"}
    files = sorted((p for p in files if p.lower().endswith(".json") and p not in {"corpus-manifest.json", "case.json", "material.json"}),
                   key=lambda p: ({"primary-material.json": 0, "secondary-material.json": 1}.get(p, 2), p))
    found = {}

    def match(hints):
        known = set()
        for hint in hints:
            known |= identity.get(hint, set())
        return known

    def process(path, combined=False):
        obj, digest = open_object(path, issues)
        if obj is None:
            return
        top = aliases(obj, SOURCE_KEYS) if isinstance(obj, dict) else []
        if isinstance(obj, dict):
            top += aliases(obj.get("metadata")) + aliases(obj.get("paper"))
        known = match(top)
        by_file = assets.get(path.name, set())
        if len(known | by_file) > 1 and not combined:
            issues.append({"code": "paper_asset_identity_conflict", "asset": path.name})
            return
        default = (known | by_file) if not combined else set()
        if not default and not combined and len(registry) == 1:
            issues.append({"code": "unassigned_asset", "asset": path.name})
        # Aggregated root metadata is the primary paper; do not pass it into unnamed rows.
        if combined and isinstance(obj, dict):
            fields = {k: v for k, v in obj.items() if k not in SOURCE_KEYS and k not in {"metadata", "title", "authors"}}
        else:
            fields = obj
        for hints, pid, original, ptr, section, role in paragraphs(fields):
            direct = match(hints)
            candidates = (direct or default) if not combined else direct
            if (not combined and direct and default and direct != default) or len(candidates) != 1:
                issues.append({"code": "paragraph_identity_unresolved", "asset": path.name, "paragraph_id": pid})
                continue
            sid = next(iter(candidates))
            key = sid, pid
            if key in found:
                if mt.norm_space(found[key][0]) != mt.norm_space(original):
                    issues.append({"code": "paragraph_text_conflict", "source_id": sid, "paragraph_id": pid,
                                   "assets": [found[key][1], path.name]})
                continue
            found[key] = (original, path.name, digest, ptr, section, role)
            registry[sid]["assets"][path.name] = digest

    for name in files:
        path = root / name
        if path.is_file() and path.resolve().parent == root:
            process(path)
    joint = root / "material.json"
    if joint.is_file() and joint.resolve().parent == root:
        process(joint, True)

    blocks = []
    for (sid, pid), (original, asset, digest, ptr, section, role) in found.items():
        for sentence, offset in mt._split_sentences(original):
            lead = len(sentence) - len(sentence.lstrip())
            if not sentence.strip():
                continue
            ref = {"source_id": sid, "paragraph_id": pid, "asset": asset,
                   "asset_sha256": digest, "json_pointer": ptr, "section": section or None}
            blocks.append(mt.Block(sid, None, sentence.strip(), offset + lead, len(blocks), role, ref))
            registry[sid]["blocks"] += 1
    for sid, entry in registry.items():
        if not entry["blocks"]:
            entry["error"] = "source has no independently assigned citable paragraphs"
    return blocks, list(registry.values()), issues
