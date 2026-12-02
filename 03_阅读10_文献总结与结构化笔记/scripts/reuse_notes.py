#!/usr/bin/env python3
"""Export and search an audited paper-evidence-notes 1.0 sidecar (offline)."""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path


CORE = ("research_question", "data", "method", "result", "conclusion", "limitation")
LABELS = dict(zip(CORE, ("研究问题", "数据与样本", "方法", "结果", "结论", "局限")))


def load(path):
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected JSON object")
    return hashlib.sha256(raw).hexdigest(), data


def read_notes(path, report):
    digest, data = load(path)
    if data.get("schema_version") != "1.0":
        raise ValueError("expected paper-evidence-notes schema 1.0")
    if report:
        _, review = load(report)
        if review.get("passed") is not True or review.get("input_file_sha256") != digest:
            raise ValueError("audit failed or does not match the exact input notes; audit them again")
    else:
        raise ValueError("an audit report for the same notes is required")
    return digest, data, review


def one(v):
    return " ".join(str(v).split())


def markdown(v):
    # Render materials as text; preserve simplified readability and prevent Markdown link/image injection.
    return re.sub(r"([\\`*_{}\[\]<>|#])", r"\\\1", one(v))


def label(loc):
    simple = (
        ("page", "PDF页"), ("page_label", "PDF页标签"), ("printed_page", "印刷页"),
        ("block", "块"), ("jats_id", "JATS"), ("xml_path", "XML"), ("json_pointer", "JSON"),
        ("pointer", "JSON"), ("line_start", "起始行"), ("line_end", "结束行"),
        ("paragraph", "段"), ("label", "编号"), ("panel", "子图"), ("row", "行"),
        ("column", "列"), ("cell", "单元")
    )
    vals = [f"{desc} {loc[k] if loc[k] != '' else '/'}" for k, desc in simple
            if k in loc and loc[k] is not None]
    return " · ".join(vals) if vals else json.dumps(loc, ensure_ascii=False, sort_keys=True)


def prepare(document):
    sources = {entry["source_id"]: entry for entry in document["sources"]}
    sections = {entry["id"]: entry for entry in document["sections"]}
    rows = []
    for n in document["notes"]:
        section = sections[n["section_id"]]
        sid = section["source_id"]
        enriched = []
        for e in n.get("evidence", []):
            src = sources[e["source_id"]]
            enriched.append({**e, "source_path": src.get("path"),
                             "source_sha256": src.get("sha256"),
                             "locator_text": label(e.get("locator", {}))})
        rows.append({**n, "source_id": sid, "section": section["heading"],
                     "section_order": section["order"], "evidence": enriched})
    order = {sid: i for i, sid in enumerate(sources)}
    rows.sort(key=lambda n: (order[n["source_id"]], n["section_order"]))
    return sources, sections, rows


def cards(document, sources, rows, digest, review):
    out = []
    for sid, source in sources.items():
        local = [n for n in rows if n["source_id"] == sid]
        fields = {}
        for field in CORE:
            group = [n for n in local if n["field"] == field]
            fields[field] = ([{"id": n["id"], "statement": n["statement"], "section": n["section"],
                               "state": n["state"], "conditions": n.get("conditions", []),
                               "checked_scope": n.get("checked_scope"), "voice": n.get("voice"),
                               "review": n.get("review"), "evidence": n["evidence"]} for n in group])
        out.append({"source": source, "fields": fields,
                    "fields_without_notes": [name for name in CORE if not fields[name]],
                    "concept_ids": [n["id"] for n in local if n["field"] == "concept"],
                    "entry_ids": [n["id"] for n in local]})
    return {"case_id": document["case_id"], "status": document["status"], "notes_sha256": digest,
            "audit_scope": "strict" if review.get("strict") else "standard",
            "cards": out, "uncertainties": document.get("uncertainties", []),
            "reuse_boundary": "A missing card field means no note was exported. Use state, conditions and source; "
                              "do not infer comparability or that a finding was unreported."}


def render(document, sources, sections, rows):
    output = ["# 文献结构化笔记", "", f"案例：{markdown(document['case_id'])} · 状态：{markdown(document['status'])}", ""]
    for sid, src in sources.items():
        output.extend(["## " + markdown(src.get("title") or sid), "",
                       "来源：" + markdown(src.get("path") or sid), ""])
        ordered = sorted((s for s in sections.values() if s["source_id"] == sid), key=lambda s: s["order"])
        for sec in ordered:
            depth, current = 3, sec
            seen = {sec["id"]}
            while current.get("parent_id") in sections and current["parent_id"] not in seen:
                current = sections[current["parent_id"]]
                seen.add(current["id"])
                depth += 1
            sec_name = markdown(sec["heading"]) + ("（阅读分区）" if sec.get("inferred") else "")
            scope = sec.get("start_locator")
            output.extend(["#" * min(depth, 6) + " " + sec_name, ""])
            if scope:
                output.extend(["章节位置：" + markdown(label(scope)), ""])
            applicable = [n for n in rows if n["section_id"] == sec["id"]]
            if not applicable:
                output.extend(["此节未导出笔记。", ""])
            for n in applicable:
                display = LABELS.get(n["field"], n["field"])
                output.append(f"- **{markdown(display)}** [{markdown(n['id'])}]（{markdown(n['state'])}）：{markdown(n['statement'])}")
                if n.get("voice"):
                    output.append("  - 表述来源：" + markdown(n["voice"]))
                if n.get("conditions"):
                    output.append("  - 条件：" + "；".join(markdown(i) for i in n["conditions"]))
                if n.get("checked_scope"):
                    check = n["checked_scope"]
                    output.append("  - 查阅范围：" + markdown("；".join(check) if isinstance(check, list) else check))
                for e in n["evidence"]:
                    hand = " [人工核验记录]" if e.get("verification") == "manual" else ""
                    pos = f"{e['source_id']} · {e.get('anchor_id', '')} · {e['locator_text']}"
                    words = "“" + markdown(e["quote"]) + "”" if e.get("quote") else ""
                    output.append(f"  - {markdown(e.get('role', 'support'))}：{markdown(pos)}{hand} {words}".rstrip())
            output.append("")
    if document.get("uncertainties"):
        output.extend(["## 不确定性", ""])
        for issue in document["uncertainties"]:
            if isinstance(issue, dict):
                note = issue.get("note_id") or issue.get("task_ref") or ""
                details = "；".join(f"{k}: {issue[k]}" for k in ("reason","checked_scope","impact","handoff") if issue.get(k))
                output.append("- " + markdown(" · ".join(i for i in (str(note), details) if i)))
            else:
                output.append("- " + markdown(issue))
    return "\n".join(output).rstrip() + "\n"


def json_text(value, pretty=True):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2 if pretty else None) + "\n"


def save(path, value):
    # Atomic replacement, one output at a time.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as handle:
        pending = Path(handle.name)
        try:
            handle.write(value)
            handle.close()
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def search(rows, args):
    terms = [normalized(v) for v in args.term if normalized(v)]
    for n in rows:
        if (args.source and n["source_id"] not in args.source
                or args.field and n["field"] not in args.field
                or args.state and n["state"] not in args.state
                or args.section and normalized(args.section) not in normalized(n["section"])):
            continue
        look = [n["statement"], n["section"], *n.get("terms", []), *n.get("conditions", [])]
        if args.in_evidence:
            look += [e.get("quote", "") for e in n["evidence"]]
        tokens = [normalized(v) for v in look]
        if all(any(term in token for token in tokens) for term in terms):
            yield n


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    export = commands.add_parser("export")
    export.add_argument("notes", type=Path)
    export.add_argument("--audit", type=Path, required=True)
    export.add_argument("--out", type=Path, required=True)
    query = commands.add_parser("query")
    query.add_argument("notes", type=Path)
    query.add_argument("--audit", type=Path, required=True)
    query.add_argument("--term", action="append", default=[], help="Repeat to require all terms; exact normalized substring.")
    query.add_argument("--source", action="append", default=[])
    query.add_argument("--field", action="append", default=[])
    query.add_argument("--state", action="append", default=[])
    query.add_argument("--section")
    query.add_argument("--in-evidence", action="store_true")
    args = parser.parse_args(argv)
    try:
        digest, data, review = read_notes(args.notes, args.audit)
        sources, sections, rows = prepare(data)
        if args.action == "query":
            matches = list(search(rows, args))
            sys.stdout.write(json_text({"case_id": data["case_id"], "status": data["status"],
                                        "notes_sha256": digest, "matches": matches, "count": len(matches)}))
            return 0
        target = args.out.resolve()
        artifacts = {
            "reading-notes.md": render(data, sources, sections, rows),
            "paper-cards.json": json_text(cards(data, sources, rows, digest, review)),
            "notes-index.jsonl": "".join(json_text(n, False) for n in rows),
        }
        protected = {p.resolve() for p in (args.notes, args.audit)}
        protected.update(Path(s["path"]).resolve() for s in sources.values() if isinstance(s.get("path"), str))
        if any((target / name).resolve() in protected or (target / name).is_symlink() for name in artifacts):
            raise ValueError("export would overwrite a source, notes, audit, or symlink")
        target.mkdir(parents=True, exist_ok=True)
        for name, value in artifacts.items():
            save(target / name, value)
        sys.stdout.write(json_text({"written": list(artifacts), "notes": len(rows), "sources": len(sources),
                                    "case_status": data["status"]}, False))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as err:
        print(f"reuse_notes: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
