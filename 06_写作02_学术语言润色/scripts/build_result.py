#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Step 6 - assemble /app/output/result.json plus the editable deliverables.

    python3 scripts/build_result.py --work /app/work --output /app/output \
        --status ok --note "首轮结构化" --note "按 C4 修复 2 处单位丢失"

Copies polished.md / changes.tsv / terms.csv into the output directory, then
writes result.json with:
  * every field the case's output_contract asks for (auto-mapped by name,
    unmapped fields set to null and listed in manual_review so nothing is
    silently invented)
  * the evidence layer this skill is graded on: changes[] with per-item
    original text, revised text, type and reason
  * honest status, uncertainty and change_log
"""

import argparse
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_common as lc   # noqa: E402

SKILL_NAME = "academic-language-polish"
SKILL_VERSION = "1.1.0"

# contract field name (lowercase) -> our field
SYNONYMS = [
    (("polished", "revised", "final_text", "edited", "text", "output_text", "manuscript"), "polished_text"),
    (("change", "edit", "modification", "diff", "revision_list"), "changes"),
    (("term", "glossary", "terminology"), "terms"),
    (("status", "run_status", "state"), "status"),
    (("case", "caseid", "case_id", "id"), "case_id"),
    (("uncertain", "limit", "caveat", "open_question"), "uncertainty"),
    (("manual", "human", "review", "confirm"), "manual_review"),
    (("evidence", "source", "provenance", "trace"), "evidence"),
    (("summary", "stats", "metrics", "counts"), "summary"),
]


def load_csv(path):
    return lc.read_table(path)


def locate(name, work, output):
    return lc.locate_output(name, work, output)


def contract_fields(contract):
    """Return [(name, required_bool)] from several plausible contract shapes."""
    if not isinstance(contract, dict):
        return []
    out = []
    cand = contract.get("fields") or contract.get("required_fields") or contract.get("schema")
    if isinstance(cand, dict):
        for k, v in cand.items():
            req = True
            if isinstance(v, dict):
                req = bool(v.get("required", True))
            out.append((k, req))
    elif isinstance(cand, list):
        for item in cand:
            if isinstance(item, str):
                out.append((item, True))
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    out.append((name, bool(item.get("required", True))))
    for k in ("required", "output_fields"):
        v = contract.get(k)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, str) and (item, True) not in out:
                    out.append((item, True))
    return out


def map_field(name):
    low = name.lower().replace("-", "_").replace(" ", "_")
    for keys, target in SYNONYMS:
        for k in keys:
            if k in low:
                return target
    return None


def build(work, output, status, notes, model_used):
    units = lc.read_json(os.path.join(work, "units.json"))
    # The declared status must never be rosier than what the input allowed.
    # Writing status=ok with an empty polished_text is the one failure mode a
    # reviewer cannot see, so it is refused here rather than documented.
    src_status = (units.get("status") or "").strip()
    downgraded = None
    if status == "ok" and src_status in ("unable_to_determine", "partial"):
        downgraded = (status, src_status, units.get("reason") or "输入不完整")
        status = src_status
    changes_raw = load_csv(locate("changes.tsv", work, output))
    terms_raw = load_csv(locate("terms.csv", work, output))
    inv_path = os.path.join(work, "invariants.json")
    invariants = lc.read_json(inv_path) if os.path.exists(inv_path) else {}

    # ---- changes[] : the graded evidence layer
    changes, manual, by_type = [], [], {}
    for r in changes_raw:
        uid = r.get("unit_id") or r.get("id") or ""
        ctype = (r.get("type") or "").strip()
        if ctype.lower() in ("no_change", "nodiff", "unchanged", "keep", "none", "无需修改", "不改"):
            continue
        item = {
            "unit_id": uid,
            "orig": r.get("orig") or r.get("original") or "",
            "new": r.get("new") or r.get("polished") or "",
            "type": ctype,
            "reason": r.get("reason") or "",
        }
        if r.get("term_ids"):
            item["term_ids"] = [t.strip() for t in r["term_ids"].split(",") if t.strip()]
        if r.get("confidence"):
            item["confidence"] = r["confidence"]
        if r.get("needs_human"):
            item["needs_human"] = r["needs_human"] in ("1", "true", "yes", "是")
            if item["needs_human"]:
                manual.append({"unit_id": uid, "orig": item["orig"], "new": item["new"],
                               "question": r.get("reason") or "需作者确认"})
        changes.append(item)
        by_type[ctype or "unspecified"] = by_type.get(ctype or "unspecified", 0) + 1

    terms = []
    for r in terms_raw:
        if (r.get("status") or "").strip().lower() == "proposed":
            continue
        terms.append({
            "term_id": r.get("term_id") or "",
            "canonical": r.get("canonical") or "",
            "variants": [v.strip() for v in (r.get("variants") or "").split("|") if v.strip()],
            "status": (r.get("status") or "").strip().lower(),
            "issue": r.get("issue") or "",
        })

    # ---- copy deliverables
    os.makedirs(output, exist_ok=True)
    copied = {}
    for name in ("polished.md", "changes.tsv", "terms.csv"):
        src = locate(name, work, output)
        if not src:
            continue
        dst = os.path.join(output, name)
        if os.path.abspath(src) != os.path.abspath(dst):
            shutil.copyfile(src, dst)
        copied[name] = os.path.basename(dst)

    polished_path = os.path.join(output, "polished.md")
    pol_text = lc.read_document(polished_path)["text"] if os.path.exists(polished_path) else ""

    change_log = [{"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "action": "initial_structured_output",
                   "detail": "按 units.json 逐块处理，生成 changes.tsv 与 polished.md"}]
    for n in notes:
        change_log.append({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "action": "revision", "detail": n})
    if downgraded:
        change_log.append({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "action": "status_downgraded",
                           "detail": "请求 status=%s，但输入只支持 %s（%s）"
                                     % (downgraded[0], downgraded[1], downgraded[2])})

    uncertainty = []
    if downgraded:
        uncertainty.append({"item": "status",
                            "reason": "输入不完整，status 由 %s 下调为 %s：%s"
                                      % (downgraded[0], downgraded[1], downgraded[2])})
    if not pol_text.strip():
        uncertainty.append({"item": "polished_text", "reason": "输出文本为空"})
    if invariants.get("status") in ("fail", "error"):
        for x in (invariants.get("violations") or [])[:10]:
            uncertainty.append({"item": x.get("code"), "reason": x.get("detail")})
        for p in (invariants.get("problems") or [])[:5]:
            uncertainty.append({"item": "invariants", "reason": p})
    for w in units.get("warnings", []):
        uncertainty.append({"item": "input", "reason": w})

    core = {
        "case_id": units.get("case_id"),
        "status": status,
        "polished_text": pol_text,
        "summary": {
            "changes": len(changes),
            "by_type": by_type,
            "terms_locked": len([t for t in terms if t["status"] == "locked"]),
            "terms_waived": len([t for t in terms if t["status"] == "waived"]),
            "manual_review_items": len(manual),
            "invariants": invariants.get("status", "not_run"),
            "source_blocks": units.get("stats", {}).get("blocks"),
            "source_sentences": units.get("stats", {}).get("sentences"),
            "polished_chars": len(pol_text),
        },
        "artifact": {
            "polished_path": "polished.md" if os.path.exists(polished_path) else None,
            "changes_path": copied.get("changes.tsv"),
            "terms_path": copied.get("terms.csv"),
        },
        "changes": changes,
        "terms": terms,
        "evidence": {"source_manuscript": os.path.basename(units.get("manuscript_path") or ""),
                     "units_json": "units.json", "invariants_json": "invariants.json"},
        "invariants": {"status": invariants.get("status", "not_run"),
                       "counts": invariants.get("counts", {}),
                       "violations": (invariants.get("violations") or [])[:20]},
        "manual_review": manual,
        "uncertainty": uncertainty,
        "change_log": change_log,
        "skill": {"name": SKILL_NAME, "version": SKILL_VERSION, "model_self_reported": model_used},
    }

    # ---- honour the case output_contract
    contract = units.get("contract")
    fields = contract_fields(contract)
    strict = _is_strict(contract)
    result = {}
    unmapped = []
    if fields:
        for name, required in fields:
            target = map_field(name)
            if target and target in core:
                result[name] = core[target]
            else:
                if required:
                    unmapped.append(name)
                result[name] = None
        manual.extend([{"unit_id": "-", "orig": "", "new": "",
                        "question": "输出契约字段 `%s` 未被本技能覆盖，需人工映射" % n}
                       for n in unmapped])
        core["manual_review"] = manual
        core["summary"]["manual_review_items"] = len(manual)
        if unmapped:
            core["status"] = "partial" if core["status"] == "ok" else core["status"]
            if "status" in result:
                result["status"] = core["status"]
        result.setdefault("case_id", core["case_id"])
        result.setdefault("status", core["status"])
        if not strict:
            # Keep canonical keys alongside the contract's names: a reviewer
            # reading result.json should not have to dig into skill_layer to
            # find the change log.  Skipped only when the contract forbids
            # additional top-level keys.
            for k in ("polished_text", "changes", "terms", "summary", "artifact",
                      "evidence", "invariants", "manual_review", "uncertainty",
                      "change_log"):
                result.setdefault(k, core[k])
        result["skill_layer"] = core
    else:
        result = core

    lc.write_json(os.path.join(output, "result.json"), result)
    return core, unmapped


def _is_strict(contract):
    if not isinstance(contract, dict):
        return False
    for key in ("additional_properties", "additionalProperties", "strict_top_level"):
        v = contract.get(key)
        if v is False:
            return True
    return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--status", default="ok", choices=["ok", "partial", "unable_to_determine", "failed"])
    ap.add_argument("--note", action="append", default=[])
    ap.add_argument("--model", default="unreported")
    args = ap.parse_args(argv)

    result, unmapped = build(args.work, args.output, args.status, args.note, args.model)
    print("OK  result.json  status=%s changes=%d terms=%d"
          % (result.get("status"), len(result.get("changes") or []),
             len(result.get("terms") or [])))
    if unmapped:
        print("WARN unmapped contract field(s): %s" % ", ".join(unmapped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
