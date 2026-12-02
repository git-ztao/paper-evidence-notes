#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Step 5 - the checklist a reviewer would run.  Run it before submitting.

    python3 scripts/audit.py --work /app/work --output /app/output

Nine checks, each printing PASS / FAIL / WARN with a one-line reason:

  C1 input      units.json and manuscript.md exist and are consistent
  C2 coverage   every body sentence has exactly one changes.tsv row
  C3 terms      no locked term is written in a non-canonical variant
  C4 invariants numbers/units/citations/figure refs/math/hedges preserved
  C5 structure  paragraph count preserved (润色不改结构)
  C6 register   no colloquial residue, no added absolutes
  C7 minimal    no silently oversized rewrite (整段重写 detected)
  C8 result     result.json valid, case_id matches, paths exist
  C9 package    submission package limits (files/500KB/2MB/UTF-8), the skill
                directory is measured automatically

Exit 0 only when no FAIL.
"""

import argparse
import difflib
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_common as lc        # noqa: E402
import invariants as inv       # noqa: E402

NO_CHANGE = {"no_change", "noc", "unchanged", "keep", "none", "无需修改", "不改"}
STYLE_SAFE_TYPES = {"grammar", "tense", "article", "preposition", "punctuation",
                    "spelling", "agreement", "plural", "spacing", "语法", "标点",
                    "介词", "冠词", "时态", "单复数"}
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode", "node_modules"}


class Report(object):
    def __init__(self):
        self.rows = []

    def add(self, cid, name, status, detail=""):
        self.rows.append({"id": cid, "name": name, "status": status, "detail": detail})

    @property
    def failed(self):
        return [r for r in self.rows if r["status"] == "FAIL"]

    def dump(self):
        width = max(len(r["name"]) for r in self.rows)
        for r in self.rows:
            print("%-4s %-*s %-6s %s" % (r["id"], width, r["name"], r["status"], r["detail"]))
        n_fail = len(self.failed)
        n_warn = len([r for r in self.rows if r["status"] == "WARN"])
        print("-" * 60)
        print("%d checks: %d PASS, %d WARN, %d FAIL"
              % (len(self.rows), len(self.rows) - n_fail - n_warn, n_warn, n_fail))
        return 0 if not n_fail else 1


def load_changes(path):
    return inv.load_changes(path)


def find_first(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--package", default="auto",
                    help="skill package dir to size-check; 'none' to skip")
    args = ap.parse_args(argv)

    rep = Report()
    work, out = args.work, args.output

    # ---------------- C1 input
    units_path = os.path.join(work, "units.json")
    man_path = os.path.join(work, "manuscript.md")
    if not (os.path.exists(units_path) and os.path.exists(man_path)):
        rep.add("C1", "input", "FAIL", "units.json / manuscript.md missing; run inventory.py")
        return rep.dump()
    doc = lc.read_json(units_path)
    src_text = lc.read_document(man_path)["text"]
    rep.add("C1", "input", "PASS",
            "%d blocks, %d sentences" % (doc["stats"]["blocks"], doc["stats"]["sentences"]))

    # ---------------- C2 coverage
    ch_path = lc.locate_output("changes.tsv", work, out)
    polished_path = lc.locate_output("polished.md", work, out)
    if not ch_path or not polished_path:
        rep.add("C2", "coverage", "FAIL", "changes.tsv or polished.md missing")
        return rep.dump()
    changes = load_changes(ch_path)
    pol_text = lc.read_document(polished_path)["text"]

    # Per-block presence alone is too weak: one row per paragraph would satisfy
    # a coverage count while leaving most sentences unexamined.  Count rows per
    # block and accept a paragraph-level row (unit_id == P05) as covering all of
    # its sentences.
    seen = Counter()
    block_level = set()
    for r in changes:
        uid = (r.get("unit_id") or r.get("id") or "").strip()
        if not uid:
            continue
        pid = uid.split("-")[0] if uid[:1] == "P" and "-" in uid else uid
        seen[pid] += 1
        if uid == pid:
            block_level.add(pid)
    missing, short, coarse = [], [], []
    for u in doc["units"]:
        if u["heading"] or not u["sentences"]:
            continue
        got = len(u["sentences"]) if u["pid"] in block_level else seen.get(u["pid"], 0)
        if got == 0:
            missing.append(u["pid"])
        elif got < len(u["sentences"]):
            short.append("%s(%d/%d)" % (u["pid"], got, len(u["sentences"])))
        elif u["pid"] in block_level and len(u["sentences"]) > 1:
            coarse.append("%s(%d)" % (u["pid"], len(u["sentences"])))
    if missing:
        rep.add("C2", "coverage", "FAIL", "%d block(s) untouched: %s"
                % (len(missing), ", ".join(missing[:8])))
    elif short:
        rep.add("C2", "coverage", "FAIL", "%d block(s) with unlogged sentences: %s"
                % (len(short), ", ".join(short[:8])))
    elif coarse:
        rep.add("C2", "coverage", "WARN",
                "logged per paragraph, not per sentence: %s" % ", ".join(coarse[:8]))
    else:
        n_body = len([u for u in doc["units"] if not u["heading"]])
        n_sent = sum(len(u["sentences"]) for u in doc["units"] if not u["heading"])
        rep.add("C2", "coverage", "PASS",
                "%d/%d body blocks, %d/%d sentences covered (%d rows)"
                % (n_body - len(missing), n_body, n_sent, n_sent, len(changes)))

    # ---------------- C3 terms
    terms_path = lc.locate_output("terms.csv", work, out)
    term_fail, term_checked = [], 0
    if terms_path:
        for row in lc.read_table(terms_path):
            if (row.get("status") or "").strip().lower() != "locked":
                continue
            canon = (row.get("canonical") or "").strip()
            variants = [v.strip() for v in re.split(r"[|；;]", row.get("variants") or "")
                        if v.strip()]
            if not canon:
                term_fail.append("%s locked without canonical" % (row.get("term_id") or "?"))
                continue
            term_checked += 1
            for var in variants:
                if var.lower() == canon.lower():
                    continue
                if _count_word(pol_text, var) > 0:
                    term_fail.append("%s -> '%s' still present" % (row.get("term_id"), var))
    if not terms_path:
        rep.add("C3", "terms", "WARN", "terms.csv absent; term consistency not enforced")
    elif term_fail:
        rep.add("C3", "terms", "FAIL", "; ".join(term_fail[:5]))
    else:
        rep.add("C3", "terms", "PASS", "%d locked term(s) enforced" % term_checked)

    # ---------------- C4 invariants
    viol, _ = inv.check_global(src_text, pol_text)
    pviol, _ = inv.check_pairs(changes)
    viol.extend(pviol)
    aviol, _ = inv.check_alignment(src_text, pol_text, changes)
    viol.extend(aviol)
    high = [x for x in viol if x["severity"] == "high"]
    if high:
        rep.add("C4", "invariants", "FAIL", "%d high-severity: %s"
                % (len(high), ", ".join(sorted({x["code"] for x in high}))))
    elif viol:
        rep.add("C4", "invariants", "WARN", "%d medium: %s"
                % (len(viol), ", ".join(sorted({x["code"] for x in viol}))))
    else:
        rep.add("C4", "invariants", "PASS",
                "numbers, units, citations, figure refs, hedges preserved; every edit accounted for")

    # ---------------- C5 structure
    src_blocks = [u for u in doc["units"] if not u["heading"]]
    pol_blocks = [b for b in lc.split_blocks(pol_text) if not b["heading"]]
    if len(src_blocks) == len(pol_blocks):
        rep.add("C5", "structure", "PASS", "%d body paragraphs preserved" % len(pol_blocks))
    else:
        rep.add("C5", "structure", "FAIL", "paragraph count %d -> %d"
                % (len(src_blocks), len(pol_blocks)))

    # ---------------- C6 register
    prof = lc.hedge_profile(pol_text)
    src_prof = lc.hedge_profile(src_text)
    new_abs = sorted(set(prof["absolutes"]) - set(src_prof["absolutes"]))
    residue = prof["colloquial"]
    if new_abs:
        rep.add("C6", "register", "FAIL", "absolute(s) added: %s" % ", ".join(new_abs[:5]))
    elif residue:
        rep.add("C6", "register", "WARN", "colloquial residue: %s" % ", ".join(residue[:5]))
    else:
        rep.add("C6", "register", "PASS", "no added absolutes, no colloquial residue")

    # ---------------- C7 minimal edit
    over = []
    for r in changes:
        orig = r.get("orig") or ""
        new = r.get("new") or ""
        if not orig or not new:
            continue
        ctype = (r.get("type") or "").strip().lower()
        if ctype in NO_CHANGE:
            continue
        ratio = difflib.SequenceMatcher(None, orig, new).ratio()
        if ratio < 0.45 and ctype in STYLE_SAFE_TYPES:
            over.append("%s(%.2f,%s)" % (r.get("unit_id") or "?", ratio, ctype))
    if over:
        rep.add("C7", "minimal-edit", "WARN",
                "rewrite on a local-fix label: %s" % ", ".join(over[:5]))
    else:
        rep.add("C7", "minimal-edit", "PASS", "no oversized rewrite under local-fix labels")

    # ---------------- C8 result.json
    res_path = find_first([os.path.join(out, "result.json"), os.path.join(work, "result.json")])
    if not res_path:
        rep.add("C8", "result", "FAIL", "result.json missing")
    else:
        try:
            res = lc.read_json(res_path)
        except Exception as exc:                      # noqa: BLE001
            rep.add("C8", "result", "FAIL", "invalid JSON: %s" % exc)
        else:
            problems = validate_result(res, doc, pol_text)
            if problems:
                rep.add("C8", "result", "FAIL", "; ".join(problems[:5]))
            else:
                rep.add("C8", "result", "PASS",
                        "case_id=%s status=%s" % (res.get("case_id"), res.get("status")))

    # ---------------- C9 package
    pkg = args.package
    if pkg == "auto":
        pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if pkg and pkg.lower() != "none":
        if os.path.isdir(pkg):
            rep.add("C9", "package", *check_package(pkg))
        else:
            rep.add("C9", "package", "WARN", "package dir not found: %s" % pkg)

    return rep.dump()


def validate_result(res, doc, pol_text):
    problems = []
    if not isinstance(res, dict):
        return ["result.json is not an object"]
    # The contract layer may rename fields; the canonical payload always lives
    # in skill_layer when one exists.
    payload = res.get("skill_layer") if isinstance(res.get("skill_layer"), dict) else res
    cid = res.get("case_id", payload.get("case_id"))
    if not cid:
        problems.append("case_id missing")
    elif doc.get("case_id") and str(cid) != str(doc["case_id"]):
        problems.append("case_id mismatch (%s != %s)" % (cid, doc["case_id"]))
    status = res.get("status", payload.get("status"))
    if status not in ("ok", "partial", "unable_to_determine", "failed"):
        problems.append("status invalid: %r" % (status,))
    art = payload.get("artifact") or {}
    pol_ref = art.get("polished_path") or payload.get("polished_path")
    if not pol_ref:
        problems.append("artifact.polished_path missing")
    changes = res.get("changes") or payload.get("changes") or res.get("change_records")
    if not changes:
        problems.append("changes[] empty")
    else:
        for i, c in enumerate(changes[:80]):
            if not isinstance(c, dict):
                problems.append("changes[%d] is not an object" % i)
                break
            if not c.get("unit_id"):
                problems.append("changes[%d] has no unit_id" % i)
                break
            if not c.get("type"):
                problems.append("changes[%d] has no type" % i)
                break
            if not c.get("reason"):
                problems.append("changes[%d] has no reason" % i)
                break
    terms = res.get("terms") or payload.get("terms")
    if terms:
        bad = [t for t in terms if t.get("status") not in ("locked", "waived")]
        if bad:
            problems.append("%d term(s) neither locked nor waived" % len(bad))
    return problems


def check_package(path):
    if not os.path.isdir(path):
        return "FAIL", "package dir not found: %s" % path
    files, total, bad = [], 0, []
    for root, dirs, names in os.walk(path):
        # __pycache__ appears the moment the scripts run; counting compiled
        # bytecode would both inflate the file count and fail the UTF-8 rule.
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            p = os.path.join(root, n)
            if n.endswith((".pyc", ".pyo")):
                continue
            if os.path.islink(p):
                bad.append("symlink:%s" % n)
                continue
            size = os.path.getsize(p)
            total += size
            files.append(p)
            if size > 500 * 1024:
                bad.append(">500KB:%s" % n)
            try:
                open(p, encoding="utf-8").read()
            except Exception:                          # noqa: BLE001
                bad.append("non-utf8:%s" % n)
    if len(files) > 50:
        bad.append("files=%d>50" % len(files))
    if total > 2 * 1024 * 1024:
        bad.append("total=%.1fKB>2MB" % (total / 1024.0))
    if bad:
        return "FAIL", "; ".join(bad[:5])
    return "PASS", "%d files, %.1f KB" % (len(files), total / 1024.0)


def _count_word(text, term):
    """Count literal occurrences of a term variant (case-insensitive).

    Literal on purpose: 'well known' must not match 'well-known', otherwise a
    locked hyphenated term could never be verified.  Hyphen/space drift is
    reported by term_scan as its own issue instead.
    """
    return len(re.findall(r"(?<![\w])" + re.escape(term) + r"(?![\w])", text, re.I))


if __name__ == "__main__":
    sys.exit(main())
