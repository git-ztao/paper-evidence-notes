#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Step 1 - read the case, find the manuscript, cut it into stable units.

    python3 scripts/inventory.py --input /input --work /app/work

Writes:
    <work>/manuscript.md    normalised plain text of the source manuscript
    <work>/units.json       case metadata + paragraphs + sentences (stable ids)

Every later step refers to these ids (P01, S03, ...), so the change log can be
quoted back to the reviewer without re-running anything.
"""

import argparse
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_common as lc   # noqa: E402

TEXT_EXT = (".md", ".markdown", ".txt", ".tex", ".latex", ".docx")
MANUSCRIPT_HINTS = ("manuscript", "draft", "paper", "text", "source", "input",
                    "原稿", "稿件", "正文", "待润色")


def find_contract(case):
    """Pull the output contract out of case.json, tolerating several shapes."""
    if not isinstance(case, dict):
        return None
    for key in ("output_contract", "outputContract", "contract"):
        if isinstance(case.get(key), dict):
            return case[key]
    return None


def pick_manuscript(input_dir, case, exclude=()):
    """Choose the manuscript file.  Explicit pointers in case.json win."""
    cands = []
    if isinstance(case, dict):
        for key in ("manuscript", "manuscript_path", "input_file", "source_file",
                    "draft", "draft_path", "text_file"):
            v = case.get(key)
            if isinstance(v, str) and v:
                p = v if os.path.isabs(v) else os.path.join(input_dir, v)
                if os.path.exists(p):
                    cands.append(p)
        for key in ("inputs", "files", "materials", "artifacts"):
            v = case.get(key)
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, str):
                        p = item if os.path.isabs(item) else os.path.join(input_dir, item)
                        if os.path.exists(p) and p.lower().endswith(TEXT_EXT):
                            cands.append(p)
                    elif isinstance(item, dict):
                        p = item.get("path") or item.get("file") or item.get("name")
                        if isinstance(p, str):
                            p = p if os.path.isabs(p) else os.path.join(input_dir, p)
                            if os.path.exists(p) and p.lower().endswith(TEXT_EXT):
                                cands.append(p)
    if cands:
        return cands[0], cands
    pool = []
    for ext in TEXT_EXT:
        pool.extend(glob.glob(os.path.join(input_dir, "**", "*" + ext), recursive=True))
    pool = [p for p in pool if os.path.abspath(p) not in exclude]
    pool = [p for p in pool if not os.path.basename(p).startswith("~$")]
    if not pool:
        return None, []

    def score(path):
        name = os.path.basename(path).lower()
        s = 0
        if any(h in name for h in MANUSCRIPT_HINTS):
            s -= 10
        if name.startswith("task") or name.startswith("readme"):
            s += 5
        s += 0 if os.path.getsize(path) > 400 else 3
        return s

    pool.sort(key=score)
    return pool[0], pool


def main(argv=None):
    ap = argparse.ArgumentParser(description="inventory the case input")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--manuscript", default=None, help="override manuscript path")
    args = ap.parse_args(argv)

    os.makedirs(args.work, exist_ok=True)
    warnings, diagnostics = [], []

    case_path = os.path.join(args.input, "case.json")
    case = {}
    if os.path.exists(case_path):
        try:
            case = lc.read_json(case_path)
        except Exception as exc:                       # noqa: BLE001
            warnings.append("case.json unreadable: %s" % exc)
            case = {}
    else:
        warnings.append("case.json not found under %s" % args.input)

    task_path = os.path.join(args.input, "task.md")
    task_text = lc.read_document(task_path)["text"] if os.path.exists(task_path) else ""
    if not task_text:
        warnings.append("task.md not found or empty")

    resources = os.path.join(args.input, "environment", "resources.yaml")
    res_text = ""
    if os.path.exists(resources):
        res_text = lc._read_text(resources)
    else:
        diagnostics.append("environment/resources.yaml absent (optional)")

    if args.manuscript:
        man_path = args.manuscript
        pool = [man_path]
        if not os.path.exists(man_path):
            diagnostics.append("--manuscript path does not exist: %s" % man_path)
            man_path = None
    else:
        man_path, pool = pick_manuscript(args.input, case, exclude=(case_path, task_path))

    if not man_path:
        reason = "no manuscript file found"
        pdfs = glob.glob(os.path.join(args.input, "**", "*.pdf"), recursive=True)
        if pdfs:
            reason += "; only PDF found (%s), text layer must be extracted first" \
                      % ", ".join(os.path.basename(p) for p in pdfs[:3])
            diagnostics.append("PDF inputs are out of scope: this skill reads text/.docx")
        doc = {"case_id": _case_id(case, args.input), "status": "unable_to_determine",
               "reason": reason, "candidates": [],
               "warnings": warnings, "diagnostics": diagnostics,
               "contract": find_contract(case), "task_excerpt": task_text[:2000],
               "units": []}
        lc.write_json(os.path.join(args.work, "units.json"), doc)
        print("FAIL: %s; wrote units.json with status=unable_to_determine" % reason)
        return 2

    doc_read = lc.read_document(man_path)
    warnings.extend(doc_read["warnings"])
    text = doc_read["text"].replace("\r\n", "\n").replace("\r", "\n")

    open(os.path.join(args.work, "manuscript.md"), "w", encoding="utf-8", newline="\n").write(text)

    blocks = lc.split_blocks(text)
    units = []
    for b in blocks:
        sents = lc.split_sentences(b["text"]) if not b["heading"] else []
        units.append({
            "pid": b["pid"],
            "heading": b["heading"],
            "lang": b["lang"],
            "chars": b["chars"],
            "text": b["text"],
            "sentences": [{"sid": b["pid"] + "-" + s["sid"], "text": s["text"]} for s in sents],
        })

    total_sent = sum(len(u["sentences"]) for u in units)
    body = [u for u in units if not u["heading"]]
    langs = {}
    for u in body:
        langs[u["lang"]] = langs.get(u["lang"], 0) + u["chars"]

    doc = {
        "case_id": _case_id(case, args.input),
        "status": "ok" if total_sent else "partial",
        "manuscript_path": man_path,
        "manuscript_format": doc_read["format"],
        "candidates": [os.path.basename(p) for p in pool],
        "lang_mix": langs,
        "stats": {
            "blocks": len(units),
            "body_blocks": len(body),
            "headings": len(units) - len(body),
            "sentences": total_sent,
            "chars": len(text),
        },
        "contract": find_contract(case),
        "contract_keys": sorted((find_contract(case) or {}).keys()),
        "task_excerpt": task_text[:2000],
        "resources_yaml_present": bool(res_text),
        "warnings": warnings,
        "diagnostics": diagnostics,
        "units": units,
    }
    lc.write_json(os.path.join(args.work, "units.json"), doc)
    print("OK  manuscript=%s  blocks=%d sentences=%d chars=%d lang=%s"
          % (os.path.basename(man_path), len(units), total_sent, len(text),
             _dominant(langs)))
    if warnings:
        for w in warnings:
            print("WARN", w)
    return 0


def _dominant(langs):
    if not langs:
        return "unknown"
    return max(langs.items(), key=lambda kv: kv[1])[0]


def _case_id(case, input_dir):
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "id", "case"):
            v = case.get(k)
            if isinstance(v, str) and v:
                return v
    return os.path.basename(os.path.abspath(input_dir)) or "unknown_case"


if __name__ == "__main__":
    sys.exit(main())
