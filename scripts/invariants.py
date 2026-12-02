#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Step 4 - invariant check.  This is the part reviewers cannot eyeball.

    python3 scripts/invariants.py --work /app/work --source /app/work/manuscript.md \
        --polished /app/output/polished.md --changes /app/output/changes.tsv

Why it exists
-------------
The failure mode this task punishes is silent drift: a hedge quietly becomes a
claim, a unit disappears, a citation number is renumbered, a sentence is
"improved" into a stronger conclusion.  None of that is visible in a diff read
by a human under time pressure, so it is checked mechanically here.

Three levels
------------
global      multiset of numbers / units / citations / figure refs / math / tags
            must be preserved.  Deleting a duplicate citation is still a
            deletion and is reported.
per-change  every orig->new pair from changes.tsv is compared for modality
            strength and negation scope.
alignment   source and polished are re-diffed from scratch (paragraph, then
            sentence) so an edit that was never logged, or logged with a stale
            `new`, is still caught.  This layer never trusts changes.tsv.

Exit code 0 = pass, 1 = violations.  Use --report-only to always exit 0.
"""

import argparse
import csv
import os
import re
import sys
from difflib import SequenceMatcher

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_common as lc   # noqa: E402

SEVERITY = {
    "NUM_LOST": "high", "UNIT_LOST": "high", "CITE_LOST": "high",
    "FIGREF_LOST": "high", "MATH_LOST": "high", "TAG_LOST": "medium",
    "NUM_ADDED": "high", "UNIT_ADDED": "medium", "CITE_ADDED": "high",
    "FIGREF_ADDED": "medium", "MATH_ADDED": "medium",
    "HEDGE_STRENGTHENED": "high", "HEDGE_WEAKENED": "medium",
    "NEGATION_SHIFT": "high", "ABSOLUTE_ADDED": "high",
    "LOG_MISMATCH": "high", "UNLOGGED_EDIT": "medium",
    "MAJOR_REWRITE": "medium", "SENTENCE_DROPPED": "medium",
    "BLOCK_DROPPED": "medium",
}

HINT = {
    "NUM_LOST": "数字在改文中消失。除非原文数字本身有误且任务允许更正，否则应原样保留。",
    "UNIT_LOST": "单位丢失或换写。单位随数字一起受保护。",
    "CITE_LOST": "引用标记消失。润色不得删除引用编号。",
    "FIGREF_LOST": "图表指向消失或编号改变。图表指向必须与原文一致。",
    "MATH_LOST": "公式片段丢失或被改写。行内公式应原样保留。",
    "TAG_LOST": "标记（上标/斜体/加粗等）丢失，可能影响排版。",
    "NUM_ADDED": "改文出现了原文没有的数字。这是新增事实，必须删除或标为待作者确认。",
    "UNIT_ADDED": "改文新增了原文没有的单位。",
    "CITE_ADDED": "改文新增了引用标记。不得凭空补引。",
    "FIGREF_ADDED": "改文新增了图表指向。",
    "MATH_ADDED": "改文新增了公式片段。",
    "HEDGE_STRENGTHENED": "限定强度被加强（may/可能 -> demonstrate/证明）。须改回或在 changes.tsv 中声明为任务要求。",
    "HEDGE_WEAKENED": "限定强度被削弱（demonstrate -> may）。须改回或声明。",
    "NEGATION_SHIFT": "否定词数量变化，否定范围可能被移动。须逐句核对。",
    "ABSOLUTE_ADDED": "改文新增绝对化表述（always/从未/首次等），属于过度断言。",
    "LOG_MISMATCH": "changes.tsv 记录的 orig 与源文一致、但 new 与改文实际内容不一致：该处改动未如实登记。",
    "UNLOGGED_EDIT": "改文有改动却没有任何 changes.tsv 行覆盖该句，审阅者无法追溯。须补登记或撤回改动。",
    "MAJOR_REWRITE": "该句改写幅度超出最小编辑原则（相似度 < 0.45），可能改变作者原意。",
    "SENTENCE_DROPPED": "整句在改文中消失。删除句子必须登记并说明理由。",
    "BLOCK_DROPPED": "整段在改文中消失（或段落数不匹配）。须确认是有意合并且已登记。",
}


def load_changes(path):
    if not path or not os.path.exists(path):
        return []
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        delim = "\t" if sample.count("\t") >= sample.count(",") else ","
        rd = csv.DictReader(fh, delimiter=delim)
        for r in rd:
            rows.append({(k or "").strip(): (v or "").strip() for k, v in r.items()})
    return rows


def check_global(src_text, pol_text):
    a = lc.extract_tokens(src_text)
    b = lc.extract_tokens(pol_text)
    violations, summary = [], {}

    pairs = [
        ("numbers", "NUM_LOST", "NUM_ADDED"),
        ("units", "UNIT_LOST", "UNIT_ADDED"),
        ("citations", "CITE_LOST", "CITE_ADDED"),
        ("author_citations", "CITE_LOST", "CITE_ADDED"),
        ("figure_refs", "FIGREF_LOST", "FIGREF_ADDED"),
        ("figure_refs_zh", "FIGREF_LOST", "FIGREF_ADDED"),
        ("math", "MATH_LOST", "MATH_ADDED"),
        ("tags", "TAG_LOST", "TAG_LOST"),
    ]
    for key, code_lost, code_added in pairs:
        missing = lc.token_multiset_diff(a[key], b[key])
        added = lc.token_multiset_diff(b[key], a[key])
        summary[key] = {"source": sum(a[key].values()), "polished": sum(b[key].values()),
                        "missing": missing, "added": added}
        for tok, cnt in missing.items():
            violations.append(v(code_lost, "%s 丢失 %d 次：%s" % (key, cnt, tok)))
        for tok, cnt in added.items():
            if code_added == code_lost:
                continue
            violations.append(v(code_added, "%s 新增 %d 次：%s" % (key, cnt, tok)))

    # Document-level hedging: catches the case where no single changes.tsv row
    # looks wrong, but the whole manuscript got more confident (could -> will).
    hs, hp = lc.hedge_profile(src_text), lc.hedge_profile(pol_text)
    strong_s = hs["level_counts"].get(2, 0) + hs["level_counts"].get(3, 0)
    strong_p = hp["level_counts"].get(2, 0) + hp["level_counts"].get(3, 0)
    weak_s = hs["level_counts"].get(0, 0)
    weak_p = hp["level_counts"].get(0, 0)
    summary["hedge"] = {"source": hs["level_counts"], "polished": hp["level_counts"],
                        "source_negations": hs["negations"], "polished_negations": hp["negations"]}
    if strong_p > strong_s and weak_p < weak_s:
        violations.append(v("HEDGE_STRENGTHENED",
                            "全文层面强断言 %d->%d 同时弱限定 %d->%d"
                            % (strong_s, strong_p, weak_s, weak_p)))
    elif hp["negations"] != hs["negations"]:
        violations.append(v("NEGATION_SHIFT", "全篇否定词 %d->%d"
                            % (hs["negations"], hp["negations"])))
    return violations, summary


def check_pairs(changes):
    violations, detail = [], []
    for r in changes:
        orig = r.get("orig") or r.get("original") or ""
        new = r.get("new") or r.get("polished") or ""
        if not orig or not new:
            continue
        uid = r.get("unit_id") or r.get("id") or "?"
        ctype = (r.get("type") or "").lower()
        note = (r.get("reason") or "") + " " + (r.get("note") or "")
        drift, info = lc.strength_drift(orig, new)
        entry = {"unit_id": uid, "drift": drift, "declared": "hedge" in ctype or "语义" in ctype,
                 "detail": info}
        detail.append(entry)
        declared = entry["declared"]
        if drift == "strengthened" and not declared:
            violations.append(v("HEDGE_STRENGTHENED", "%s 限定强度加强且未声明" % uid))
        elif drift == "weakened" and not declared:
            violations.append(v("HEDGE_WEAKENED", "%s 限定强度削弱且未声明" % uid))
        if info.get("negation_shift") and not declared:
            violations.append(v("NEGATION_SHIFT", "%s 否定词数量 %d -> %d"
                                % (uid, info["orig_negations"], info["new_negations"])))
        a_abs = set(lc.hedge_profile(orig)["absolutes"])
        b_abs = set(lc.hedge_profile(new)["absolutes"])
        for t in sorted(b_abs - a_abs):
            violations.append(v("ABSOLUTE_ADDED", "%s 新增绝对化表述：%s" % (uid, t)))
    return violations, detail


def v(code, detail):
    return {"code": code, "severity": SEVERITY.get(code, "medium"), "detail": detail,
            "hint": HINT.get(code, "")}


# ------------------------------------------------------- source-vs-polished
# check_pairs() can only see what changes.tsv admits to.  An edit that was never
# logged, or logged with a stale `new` value, is invisible to it -- which is
# exactly how a silent hedge upgrade slips through review.  The functions below
# rebuild the diff from the two documents themselves, so the audit does not
# depend on the tool's own bookkeeping being honest.

def _norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _sim(a, b):
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _declared_index(changes):
    """(orig_norm, new_norm, unit_id) for every logged row."""
    out = []
    for r in changes:
        orig = _norm_ws(r.get("orig") or r.get("original") or "")
        new = _norm_ws(r.get("new") or r.get("polished") or "")
        if orig:
            out.append((orig, new, r.get("unit_id") or r.get("id") or "?"))
    return out


def _coverage(text, declared):
    """"exact" | "container" | None -- how changes.tsv accounts for a sentence.

    exact      a row whose orig is this very sentence: its `new` must match the
               file, otherwise the log is stale (LOG_MISMATCH).
    container  a row logging a whole paragraph: sentence-level comparison of
               `new` is meaningless, so only the hedge check runs.
    """
    exact = container = False
    for orig, _new, _uid in declared:
        if not orig:
            continue
        if orig == text:
            exact = True
        elif len(min((orig, text), key=len)) >= 12 and (orig in text or text in orig):
            # 12 chars, not 25: a full Chinese sentence is often only ~20 wide,
            # and a paragraph-level log has to be able to cover it.
            container = True
    return "exact" if exact else ("container" if container else None)


def _exactly_logged(src, pol, declared):
    """True when a row records precisely this src->pol pair."""
    for orig, new, _uid in declared:
        if orig == src and new == pol:
            return True
    return False


def _align_blocks(src_blocks, pol_blocks):
    """Pair source and polished paragraphs.  Index alignment when the shape is
    unchanged (the normal case), greedy best-match otherwise."""
    if len(src_blocks) == len(pol_blocks):
        return [(s, p) for s, p in zip(src_blocks, pol_blocks)]
    pairs, used = [], set()
    for pb in pol_blocks:
        ptxt = _norm_ws(pb["text"])
        best, best_r = None, 0.0
        for idx, sb in enumerate(src_blocks):
            if idx in used:
                continue
            r = _sim(_norm_ws(sb["text"]), ptxt)
            if r > best_r:
                best, best_r = idx, r
        if best is not None and best_r >= 0.35:
            used.add(best)
            pairs.append((src_blocks[best], pb))
        else:
            pairs.append((None, pb))
    for idx, sb in enumerate(src_blocks):
        if idx not in used:
            pairs.append((sb, None))
    pairs.sort(key=lambda x: (x[0] or x[1])["pid"])
    return pairs


def _merged_away(text, haystack):
    """True when a 'missing' sentence actually survives inside a merged one."""
    toks = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", text.lower())
    if len(toks) < 4:
        return True
    return sum(1 for t in toks if t in haystack) / float(len(toks)) >= 0.8


def _align_sentences(s, p):
    """Pair sentences inside one paragraph; returns (src_sent, pol_sent) pairs.

    Inside a replace run, sentences are matched by similarity rather than by
    position: when one of three sentences is deleted and another rewritten, a
    positional pairing compares the wrong texts and the deletion goes unseen.
    """
    ss = lc.split_sentences(s)
    ps = lc.split_sentences(p)
    if not ss or not ps:
        return []
    sm = SequenceMatcher(None, [_norm_ws(x["text"]) for x in ss],
                         [_norm_ws(x["text"]) for x in ps], autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete":
            for k in range(i1, i2):
                out.append((ss[k], None))
            continue
        if tag == "insert":
            continue                              # added sentence: not a risk
        grp_s, grp_p = ss[i1:i2], ps[j1:j2]
        cand = []
        for ai, a in enumerate(grp_s):
            at = _norm_ws(a["text"])
            for bi, b in enumerate(grp_p):
                cand.append((_sim(at, _norm_ws(b["text"])), ai, bi))
        cand.sort(reverse=True)
        used_s, used_p, matched = set(), set(), []
        for r, ai, bi in cand:
            if r < 0.3 or ai in used_s or bi in used_p:
                continue
            used_s.add(ai)
            used_p.add(bi)
            matched.append((ai, bi))
        for ai, bi in sorted(matched):
            out.append((grp_s[ai], grp_p[bi]))
        hay = " ".join(_norm_ws(x["text"]) for x in grp_p).lower()
        for ai, a in enumerate(grp_s):
            if ai not in used_s and not _merged_away(_norm_ws(a["text"]), hay):
                out.append((a, None))
    return out


def _hedge_violations(uid, orig, new, violations):
    """Shared drift judgement for one text pair."""
    drift, info = lc.strength_drift(orig, new)
    if drift == "strengthened":
        violations.append(v("HEDGE_STRENGTHENED", "%s 限定强度加强 %s -> %s"
                            % (uid, _fmt(info["orig"]), _fmt(info["new"]))))
    elif drift == "weakened":
        violations.append(v("HEDGE_WEAKENED", "%s 限定强度削弱 %s -> %s"
                            % (uid, _fmt(info["orig"]), _fmt(info["new"]))))
    if info.get("negation_shift"):
        violations.append(v("NEGATION_SHIFT", "%s 否定词数量 %d -> %d"
                            % (uid, info["orig_negations"], info["new_negations"])))
    a_abs = set(lc.hedge_profile(orig)["absolutes"])
    b_abs = set(lc.hedge_profile(new)["absolutes"])
    for t in sorted(b_abs - a_abs):
        violations.append(v("ABSOLUTE_ADDED", "%s 新增绝对化表述：%s" % (uid, t)))
    return drift


def _fmt(counts):
    return "/".join(str(counts.get(k, 0)) for k in (0, 1, 2, 3))


def check_alignment(src_text, pol_text, changes):
    """Independent source->polished audit.  Does not trust changes.tsv."""
    violations, detail = [], []
    declared = _declared_index(changes)
    src_blocks = lc.split_blocks(src_text)
    pol_blocks = lc.split_blocks(pol_text)

    for sb, pb in _align_blocks(src_blocks, pol_blocks):
        if sb is None:
            if len(_norm_ws(pb["text"])) >= 40 and not pb["heading"]:
                violations.append(v("BLOCK_DROPPED", "改文多出整段 %s，源文无对应" % pb["pid"]))
            continue
        if pb is None:
            if len(_norm_ws(sb["text"])) >= 40 and not sb["heading"]:
                violations.append(v("BLOCK_DROPPED", "源文整段 %s 在改文中消失" % sb["pid"]))
            continue
        if _norm_ws(sb["text"]) == _norm_ws(pb["text"]):
            detail.append({"block": sb["pid"], "status": "unchanged"})
            continue

        drift_rows = 0
        for s_sent, p_sent in _align_sentences(sb["text"], pb["text"]):
            if s_sent is None:
                continue                        # new sentence, not a preservation risk
            stxt = _norm_ws(s_sent["text"])
            uid = "%s-%s" % (sb["pid"], s_sent["sid"])
            if p_sent is None:
                if len(stxt) >= 20:
                    violations.append(v("SENTENCE_DROPPED",
                                        "%s 整句在改文中消失：%s" % (uid, stxt[:60])))
                continue
            ptxt = _norm_ws(p_sent["text"])
            if stxt == ptxt:
                continue
            if _exactly_logged(stxt, ptxt, declared):
                continue                        # logged and faithful -> check_pairs owns it
            drift_rows += 1
            cover = _coverage(stxt, declared)
            if cover == "exact":
                # Logged sentence-for-sentence, but the recorded `new` is stale.
                violations.append(v("LOG_MISMATCH",
                                    "%s changes.tsv 的 new 与改文实际内容不一致" % uid))
            elif cover is None:
                if _sim(stxt, ptxt) < 0.45:
                    violations.append(v("MAJOR_REWRITE", "%s 相似度 %.2f：%s => %s"
                                        % (uid, _sim(stxt, ptxt), stxt[:40], ptxt[:40])))
                else:
                    violations.append(v("UNLOGGED_EDIT", "%s 改动未登记：%s" % (uid, stxt[:60])))
            _hedge_violations(uid, stxt, ptxt, violations)
        detail.append({"block": sb["pid"], "status": "diffed",
                       "unlogged_or_mismatched": drift_rows})
    return violations, detail


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--source", default=None)
    ap.add_argument("--polished", default=None)
    ap.add_argument("--changes", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args(argv)

    src_path = args.source or os.path.join(args.work, "manuscript.md")
    pol_path = args.polished or os.path.join(args.work, "polished.md")
    out_path = args.out or os.path.join(args.work, "invariants.json")

    problems = []
    src_text = pol_text = ""
    if os.path.exists(src_path):
        src_text = lc.read_document(src_path)["text"]
    else:
        problems.append("source manuscript missing: %s" % src_path)
    if os.path.exists(pol_path):
        pol_text = lc.read_document(pol_path)["text"]
    else:
        problems.append("polished text missing: %s" % pol_path)

    violations, summary = [], {}
    pairs, alignment = [], []
    if src_text and pol_text:
        violations, summary = check_global(src_text, pol_text)
        ch_path = args.changes or os.path.join(args.work, "changes.tsv")
        if not args.changes and not os.path.exists(ch_path):
            # the change log normally lives next to the polished text
            alt = os.path.join(os.path.dirname(os.path.abspath(pol_path)), "changes.tsv")
            if os.path.exists(alt):
                ch_path = alt
        changes = load_changes(ch_path)
        pv, pairs = check_pairs(changes)
        violations.extend(pv)
        av, alignment = check_alignment(src_text, pol_text, changes)
        violations.extend(av)

    high = [x for x in violations if x["severity"] == "high"]
    # Missing inputs are not "nothing to report": reporting PASS there would let
    # an empty run look like a clean one.
    status = "error" if problems else ("pass" if not violations else "fail")
    result = {
        "status": status,
        "checked": {"source": os.path.basename(src_path), "polished": os.path.basename(pol_path),
                    "changes_rows": len(pairs)},
        "global": summary,
        "per_change": pairs,
        "alignment": alignment,
        "violations": violations,
        "counts": {"total": len(violations), "high": len(high)},
        "problems": problems,
    }
    lc.write_json(out_path, result)

    if problems:
        for p in problems:
            print("ERROR", p)
        print("ERROR  could not verify the pair, nothing was checked")
        return 2
    if not violations:
        print("PASS  invariants preserved (numbers/units/citations/figure refs/math/hedges)")
    else:
        for x in violations:
            print("%-8s %-20s %s" % (x["severity"].upper(), x["code"], x["detail"]))
        print("FAIL  %d violation(s), %d high" % (len(violations), len(high)))
        print("      detail -> %s" % out_path)
    if args.report_only:
        return 0
    return 0 if not violations else 1


if __name__ == "__main__":
    sys.exit(main())
