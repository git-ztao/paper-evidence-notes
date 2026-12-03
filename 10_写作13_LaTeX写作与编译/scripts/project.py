"""Stage editable TeX sources and record exact original/revised changes."""
import difflib
import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

EDITABLE = {".tex", ".bib", ".bst", ".sty", ".cls", ".clo", ".def", ".cfg", ".ltx",
            ".bbx", ".cbx", ".lbx", ".ist", ".xdy", ".bbl", ".dat", ".tikz", ".pgf"}
ASSETS = {".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".tif", ".tiff", ".ps",
          ".csv", ".tsv", ".txt", ".otf", ".ttf", ".pfb", ".tfm", ".enc"}
BLOCK_DIR = {".git", "__pycache__", ".venv", "build", "output", "outputs"}
CAP_FILES, CAP_BYTES = 2000, 200_000_000


def in_dir(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def linked(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def pin(root, name):
    p, root = Path(name), Path(root).resolve()
    p = p if p.is_absolute() else root / p
    if not in_dir(p, root) or not p.is_file() or linked(p):
        raise ValueError(f"Project file missing or outside input: {name}")
    return p.resolve()


def digest(path):
    d = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            d.update(block)
    return d.hexdigest()


def stage(root, main_path, out, old_revisions=()):
    root, target = Path(root).resolve(), Path(out).resolve()
    if not in_dir(main_path, root):
        raise ValueError("Main file is outside supplied input")
    main_rel = Path(main_path).resolve().relative_to(root)
    # Each run gets a new directory. A prior output can never supply an aux or PDF.
    i = 1
    while True:
        slot = target / f"project-{i:03d}"
        try:
            slot.mkdir(parents=True)
            break
        except FileExistsError:
            i += 1
    ignore = {Path(v).resolve() for v in old_revisions if v}
    rows, skipped, count = [], [], 0
    for directory, dirs, files in os.walk(root):
        cur = Path(directory)
        dirs[:] = [d for d in sorted(dirs) if d not in BLOCK_DIR and not linked(cur / d)
                   and (cur / d).resolve() != slot
                   and ((cur / d).resolve() != target or target == root)]
        for name in sorted(files):
            p = cur / name
            claimed = p.relative_to(root).as_posix()
            if p.suffix.lower() not in EDITABLE | ASSETS or name.lower() in {"task.md", "case.json"}:
                continue
            if linked(p) or not in_dir(p, root):
                skipped.append({"path": claimed, "reason": "symlink/reparse point outside copy scope"})
                continue
            if p.resolve() in ignore:
                continue
            size = p.stat().st_size
            if len(rows) >= CAP_FILES or count + size > CAP_BYTES:
                skipped.append({"path": claimed, "reason": "project staging size limit"})
                continue
            goal = slot / claimed
            goal.parent.mkdir(parents=True, exist_ok=True)
            before = digest(p)
            shutil.copyfile(p, goal)
            if before != digest(goal) or before != digest(p):
                raise ValueError(f"Source changed while copied: {claimed}")
            rows.append({"path": goal.relative_to(target).as_posix(), "input": claimed,
                         "sha256": before, "bytes": size})
            count += size
    deliver_main = slot / main_rel
    if not deliver_main.is_file():
        raise ValueError("Editable main was not copied")
    return {"root": slot.relative_to(target).as_posix(), "main": deliver_main.relative_to(target).as_posix(),
            "inputs": rows, "skipped": skipped}


def verify_staged(output, rows):
    try:
        return all(digest(Path(output) / row["path"]) == row["sha256"] for row in rows)
    except OSError:
        return False


def diff(old, new, root):
    before, after = Path(old), Path(new)
    return "".join(difflib.unified_diff(
        before.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True),
        after.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True),
        fromfile=before.relative_to(root).as_posix(), tofile=after.relative_to(root).as_posix(),
    ))


def compare_trees(root, baseline):
    """Return real content changes between an original tree and a work copy."""
    root, baseline = Path(root).resolve(), Path(baseline).resolve()

    def inventory(tree):
        rows = {}
        for directory, dirs, files in os.walk(tree):
            cur = Path(directory)
            dirs[:] = [d for d in sorted(dirs) if d not in BLOCK_DIR and not linked(cur / d)]
            for name in sorted(files):
                path = cur / name
                if path.suffix.lower() not in EDITABLE | ASSETS or linked(path):
                    continue
                if name.lower() in {"case.json", "task.md"}:
                    continue
                rel = path.relative_to(tree).as_posix()
                rows[rel] = path
        return rows

    current, original = inventory(root), inventory(baseline)
    changes, patches = [], []
    for rel in sorted(set(current) | set(original)):
        before, after = original.get(rel), current.get(rel)
        before_hash = digest(before) if before else None
        after_hash = digest(after) if after else None
        if before_hash == after_hash:
            continue
        action = "added" if before is None else "deleted" if after is None else "modified"
        changes.append({"action": action, "path": rel,
                        "before_sha256": before_hash, "after_sha256": after_hash})
        if before and after and before.suffix.lower() in EDITABLE and after.suffix.lower() in EDITABLE:
            patches.append("".join(difflib.unified_diff(
                before.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True),
                after.read_text(encoding="utf-8-sig", errors="replace").splitlines(keepends=True),
                fromfile="original/" + rel, tofile="revised/" + rel)))
    return changes, "".join(patches)


def specs(v):
    if isinstance(v, list):
        out = {}
        for x in v:
            if isinstance(x, str):
                out[x] = {}
            if isinstance(x, dict):
                key = x.get("name") or x.get("field") or x.get("key")
                if isinstance(key, str):
                    out[key] = x
        return out
    if isinstance(v, dict):
        required = specs(v.get("required", []))
        if isinstance(v.get("properties"), dict):
            return {**required, **v["properties"]}
        if isinstance(v.get("fields"), (list, dict)):
            return {**required, **specs(v["fields"])}
        if set(v) <= {"type", "required", "title", "description", "$schema", "additionalProperties"}:
            return required
        return v
    return {}


def conform(value, spec):
    """Recursively apply object/list shapes, including additionalProperties."""
    if not isinstance(spec, dict):
        return value
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        return [conform(item, spec["items"]) for item in value]
    if not isinstance(value, dict):
        return value
    props = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
    out = dict(value)
    for key, child in props.items():
        if key in out:
            out[key] = conform(out[key], child)
    additional = spec.get("additionalProperties", True)
    if additional is False:
        return {key: out[key] for key in props if key in out}
    if isinstance(additional, dict):
        for key in list(out):
            if key not in props:
                out[key] = conform(out[key], additional)
    return out


def good(value, spec):
    types = {"string": str, "array": list, "object": dict, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    if isinstance(spec, str):
        typ = spec
    elif isinstance(spec, dict):
        typ = spec.get("type")
        if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
            return False
        if "const" in spec and spec["const"] != value:
            return False
        if isinstance(value, list) and isinstance(spec.get("items"), dict):
            if not all(good(el, spec["items"]) for el in value):
                return False
        if isinstance(value, dict):
            req = spec.get("required")
            if isinstance(req, list) and any(k not in value for k in req):
                return False
            props = spec.get("properties")
            if isinstance(props, dict) and any(k in value and not good(value[k], p) for k,p in props.items()):
                return False
            if spec.get("additionalProperties") is False and isinstance(props, dict):
                if any(k not in props for k in value):
                    return False
            if isinstance(spec.get("additionalProperties"), dict) and isinstance(props, dict):
                extra = spec["additionalProperties"]
                if any(k not in props and not good(v, extra) for k, v in value.items()):
                    return False
    else:
        return True
    if isinstance(typ, list):
        return any(good(value, t) for t in typ)
    if not isinstance(typ, str) or typ not in types:
        return True
    return isinstance(value, types[typ]) and not (typ in {"number", "integer"} and isinstance(value, bool))


def bind_contract(result, case, overrides):
    contract = case.get("output_contract")
    result["output_contract"] = contract
    project = result.get("project") or {}
    alias = {"main_tex": project.get("main"), "editable_source": project.get("main"),
             "pdf": result.get("build", {}).get("pdf"), "change_records": result.get("change_log"),
             "output_files": result.get("artifacts"), "reproduction_manifest": "reproduce.json"}
    defaults = result.get("status")
    fields = specs(contract)
    spec_status = fields.get("status")
    choices = spec_status.get("enum") if isinstance(spec_status, dict) else None
    status_alts = {"success": ("success", "completed", "complete", "ok"),
                   "partial": ("partial", "partially_completed"),
                   "error": ("error", "failed", "blocked", "unable_to_determine")}
    pending = []
    locked = {"case_id", "status", "sources", "uncertainty", "change_log", "output_contract"}
    for k, spec in fields.items():
        if k == "status":
            continue
        value = (result.get(k) if k in locked else
                 (overrides[k] if k in overrides else result.get(k, alias.get(k))))
        value = conform(value, spec)
        if (value is None and k not in result and k not in overrides and k not in alias) or not good(value, spec):
            pending.append(k)
            if k not in locked:
                # Preserve internal audited core values in the report even when the case wants
                # this same field in a different form.
                if k in result:
                    result.setdefault("verified_context", {})[k] = result[k]
                result[k] = None
        else:
            result[k] = value
    if pending:
        if defaults == "success":
            defaults = "partial"
        reason = "输出契约字段未满足：" + "、".join(pending)
        result.setdefault("status_reason", []).append(reason)
        result["uncertainty"].append({"kind": "output_contract", "fields": pending,
                                      "note": reason + "；请按案例真实含义通过 --contract-values 补足"})
    if isinstance(choices, list):
        label = next((x for x in status_alts[defaults] if x in choices), None)
        if label is None:
            reason = "没有与实际完成度对应的可识别状态枚举"
            result["uncertainty"].append({"kind": "status_contract", "note": reason})
            result.setdefault("status_reason", []).append(reason)
            if defaults == "success":
                defaults = "partial"
                label = next((x for x in status_alts["partial"] if x in choices), None)
        result["status"] = label or defaults
    else:
        result["status"] = defaults
    projected = bool(isinstance(contract, dict) and contract.get("additionalProperties") is False)
    internal_audit = copy.deepcopy(result) if projected else None
    if projected:
        for key in list(result):
            if key not in fields:
                del result[key]
    return {"projected": projected, "valid": good(result, contract) if contract else True,
            "audit": internal_audit}
