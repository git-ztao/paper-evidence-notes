#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Step 2 - build the term table before touching a single sentence.

    python3 scripts/term_scan.py --work /app/work

Reads  <work>/units.json
Writes <work>/terms.csv   (the table the model fills in and the audit enforces)
Writes <work>/term_report.md

The scan is deliberately mechanical. It does not decide what the correct term
is -- it finds the places where a decision is required, so nothing drifts
silently between the introduction and the methods.

CSV columns
    term_id     T01, T02 ...      stable id quoted in the change log
    canonical   empty until the model fills it
    variants    surface forms found in the source, ' | ' separated
    count       total occurrences
    locations   block ids, truncated
    issue       acronym_first_use | case_variant | hyphen_variant |
                bilingual_pair | repeated_phrase | expansion_mismatch
    suggestion  what a human would check
    status      proposed (scan) -> locked (model) -> waived (model + reason)
"""

import argparse
import csv
import os
import re
import sys
from collections import OrderedDict, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_common as lc   # noqa: E402

STOP = set("""a an the and or but if then than that this these those of in on at to for from
with without by as is are was were be been being it its their our we they he she which who
whom whose not no can could may might must should would will shall do does did have has had
also such more most less least other another same very much many few both each either neither
here there where when while because although though since thus therefore however moreover
furthermore meanwhile whereas whether among between within across during after before under
over about into onto upon per via vs etc et al fig figure table eq equation section appendix
""".split())

ACR = re.compile(r"\b([A-Z][A-Z0-9]{1,7})s?\b")
EXP1 = re.compile(r"([A-Za-z][A-Za-z0-9\-\s]{2,60}?)\s*\(([A-Z][A-Z0-9]{1,7})s?\)")
EXP2 = re.compile(r"\b([A-Z][A-Z0-9]{1,7})s?\s*\(([A-Za-z][A-Za-z0-9\-\s]{2,60}?)\)")
HYPH = re.compile(r"\b([A-Za-z]{2,})-([A-Za-z]{2,})\b")
HYPH_NUM = re.compile(r"\b([A-Za-z]{1,6})-(\d{1,4})\b")   # miR-21 / IL-6
BILING = re.compile(r"([\u4e00-\u9fff]{2,12})\s*[（(]\s*([A-Za-z][^()（）]{1,60}?)\s*[)）]")
CJK_RUN = re.compile(r"[\u4e00-\u9fff]{4,40}")
WORD = re.compile(r"[A-Za-z][A-Za-z\-']+")
CJK_TERM = re.compile(r"[\u4e00-\u9fff]{2,8}")


def load_units(work):
    path = os.path.join(work, "units.json")
    if not os.path.exists(path):
        raise SystemExit("units.json missing - run inventory.py first")
    return lc.read_json(path)


def iter_sentences(doc):
    for u in doc.get("units", []):
        for s in u.get("sentences", []):
            yield u["pid"], s["sid"], s["text"]


def scan(doc):
    rows = []

    # ---- acronyms and their first use -----------------------------------
    first_seen = OrderedDict()
    expansions = defaultdict(set)
    for pid, sid, text in iter_sentences(doc):
        for m in EXP1.finditer(text):
            expansions[m.group(2)].add(m.group(1).strip().lower())
        for m in EXP2.finditer(text):
            expansions[m.group(1)].add(m.group(2).strip().lower())
        for m in ACR.finditer(text):
            tok = m.group(1)
            if tok in ("I", "A"):
                continue
            if len(tok) < 2:
                continue
            if re.fullmatch(r"(?:19|20)\d{2}", tok):
                continue
            first_seen.setdefault(tok, []).append((pid, sid, text))

    for acr, hits in first_seen.items():
        if len(hits) < 1:
            continue
        pid, sid, text = hits[0]
        probe = _ascii_parens(text)
        has_expansion_here = bool(re.search(
            r"(?:%s\s*\(|\([^)]*%s\))" % (re.escape(acr), re.escape(acr)), probe))
        if len(expansions.get(acr, ())) > 1:
            rows.append(_row("expansion_mismatch", acr, sorted(expansions[acr]),
                             len(hits), [h[0] for h in hits],
                             "acronym is expanded to more than one full form"))
        elif not has_expansion_here and len(hits) > 1:
            rows.append(_row("acronym_first_use", acr, [acr], len(hits),
                             [h[0] for h in hits],
                             "first use looks unexpanded; confirm the long form"))

    # ---- case / hyphen variants -----------------------------------------
    # Capitalising a word at the start of a sentence is grammar, not a term
    # inconsistency: "Agent" at the beginning of a sentence and "agent" in the
    # middle is not drift.  A variant is only reported when the other form
    # turns up somewhere that is not sentence-initial.
    surface = defaultdict(set)
    where = defaultdict(list)
    mid_sentence = defaultdict(bool)
    for pid, sid, text in iter_sentences(doc):
        for m in WORD.finditer(text):
            w = m.group(0).strip("-'")
            if len(w) < 4:
                continue
            key = w.lower()
            surface[key].add(w)
            where[key].append(pid)
            if w != key:
                j = m.start() - 1
                while j >= 0 and text[j] in " \t\n\"'“‘（([《":
                    j -= 1
                if j >= 0 and text[j] not in ".!?。！？；;:：":
                    mid_sentence[key] = True
    for key, forms in surface.items():
        if len(forms) > 1 and key not in STOP:
            if len(key) < 4:
                continue
            if not mid_sentence[key]:
                continue
            rows.append(_row("case_variant", key, sorted(forms), len(where[key]),
                             where[key], "same term written with different casing"))

    # hyphen vs joined (words, and gene/protein symbols like miR-21 / miR21)
    hyph_map = defaultdict(set)
    for pid, sid, text in iter_sentences(doc):
        for m in HYPH.finditer(text):
            hyph_map[(m.group(1) + m.group(2)).lower()].add(m.group(0))
        for m in HYPH_NUM.finditer(text):
            hyph_map[(m.group(1) + m.group(2)).lower()].add(m.group(0))
    whole = _all_text(doc).lower()
    seen_hyph = set()
    for key, forms in sorted(hyph_map.items()):
        if key in seen_hyph:
            continue
        seen_hyph.add(key)
        best = sorted(forms, key=lambda f: (-_literal_count(whole, f.lower()), f))[0]
        a, b = best.lower().split("-", 1)
        present = [x for x in (best.lower(), a + " " + b, a + b)
                   if _literal_count(whole, x)]
        if len(present) > 1:
            pids = []
            for pid, sid, t in iter_sentences(doc):
                tl = t.lower()
                if any(_literal_count(tl, x) for x in present) and pid not in pids:
                    pids.append(pid)
            rows.append(_row("hyphen_variant", best, sorted({best} | set(present)),
                             len(present), pids,
                             "hyphenated, spaced and joined forms all appear"))

    # ---- bilingual pairs -------------------------------------------------
    pairs = defaultdict(set)
    pids = defaultdict(list)
    for pid, sid, text in iter_sentences(doc):
        for m in BILING.finditer(text):
            pairs[m.group(1)].add(m.group(2).strip())
            pids[m.group(1)].append(pid)
    for zh, forms in pairs.items():
        if len(forms) >= 1:
            rows.append(_row("bilingual_pair", zh, sorted(forms), len(pids[zh]),
                             pids[zh], "confirm the Chinese-English pair is one-to-one"))

    # ---- repeated multiword phrases as candidate terms -------------------
    grams = defaultdict(int)
    gram_pid = defaultdict(list)
    for pid, sid, text in iter_sentences(doc):
        words = [w.lower() for w in WORD.findall(text)]
        for n in (2, 3):
            for i in range(len(words) - n + 1):
                seq = words[i:i + n]
                if seq[0] in STOP or seq[-1] in STOP:
                    continue
                if any(w in STOP for w in seq):
                    continue
                key = " ".join(seq)
                grams[key] += 1
                gram_pid[key].append(pid)
    for key, c in grams.items():
        if c >= 3:
            rows.append(_row("repeated_phrase", key, [key], c,
                             gram_pid[key], "candidate term; fix one canonical form"))

    # ---- Chinese near-variants (线粒体膜电位 / 线粒体膜电势) --------------
    # Fixed-length windows only. Sliding windows of several lengths produce
    # nested forms of the same phrase and drown the report in false positives;
    # comparing one width, grouped by a shared prefix, keeps only pairs that
    # really differ in the last character.
    ZH_LEN = 6
    ZH_END_STOP = set("的了是在和与或也都还而但很更最不无未为以对从把被")
    zh_forms = defaultdict(set)
    zh_pids = defaultdict(set)
    for pid, sid, text in iter_sentences(doc):
        for run in CJK_RUN.findall(text):
            n = len(run)
            if n < ZH_LEN:
                continue
            for i in range(n - ZH_LEN + 1):
                g = run[i:i + ZH_LEN]
                if g[-1] in ZH_END_STOP:
                    continue
                zh_forms[g[:-1]].add(g)
                zh_pids[g].add(pid)
    for prefix, forms in zh_forms.items():
        if len(forms) < 2:
            continue
        if prefix[-1] in "的地得和与是在为对把被从":     # attachment, not a term
            continue
        real = sorted(forms, key=lambda x: (-len(zh_pids[x]), x))
        involved = set()
        for f in real:
            involved |= zh_pids[f]
        if len(involved) < 2:
            continue                     # same sentence only: inflection, not drift
        rows.append(_row("zh_near_variant", real[0], real,
                         sum(len(zh_pids[f]) for f in real),
                         [p for f in real for p in sorted(zh_pids[f])],
                         "near-identical Chinese terms; confirm one canonical form "
                         "(a shared prefix by coincidence can be waived)"))

    # dedupe by (issue, canonical)
    seen, out = set(), []
    for r in rows:
        sig = (r["issue"], r["canonical"])
        if sig in seen:
            continue
        seen.add(sig)
        out.append(r)
    out.sort(key=lambda r: (r["issue"], -int(r["count"])))
    for i, r in enumerate(out, 1):
        r["term_id"] = "T%02d" % i
    return out


def _all_text(doc):
    return "\n".join(u.get("text", "") for u in doc.get("units", []))


def _ascii_parens(s):
    return s.replace("（", "(").replace("）", ")")


def _count_phrase(text, phrase):
    """Whole-phrase count, tolerant of hyphen vs space at the joint."""
    pat = re.escape(phrase).replace(r"\ ", r"[\s\-]?")
    return len(re.findall(r"(?<![\w])" + pat + r"(?![\w])", text, re.I))


def _literal_count(text, phrase):
    """Exact surface-form count: 'well known' must not answer for 'well-known'.

    Used when listing *which* spellings actually occur; the tolerant count above
    is for deciding whether a spelling is attested at all.
    """
    if not phrase:
        return 0
    return len(re.findall(r"(?<![\w])" + re.escape(phrase) + r"(?![\w])", text, re.I))


def _row(issue, canonical, variants, count, locations, suggestion):
    locs = []
    for p in locations:
        if p and p not in locs:
            locs.append(p)
    return {
        "term_id": "",
        "canonical": canonical,
        "variants": " | ".join(variants),
        "count": int(count),
        "locations": ",".join(locs[:12]),
        "issue": issue,
        "suggestion": suggestion,
        "status": "proposed",
    }


FIELDS = ["term_id", "canonical", "variants", "count", "locations", "issue",
          "suggestion", "status"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args(argv)

    doc = load_units(args.work)
    rows = scan(doc)

    csv_path = os.path.join(args.work, "terms.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    by_issue = defaultdict(int)
    for r in rows:
        by_issue[r["issue"]] += 1
    md = ["# 术语扫描报告", "",
          "源文件：`%s`" % os.path.basename(doc.get("manuscript_path", "")),
          "", "| 问题类型 | 条数 | 含义 |", "|---|---|---|",
          "| acronym_first_use | %d | 缩写首次出现疑似未给全称 |" % by_issue["acronym_first_use"],
          "| expansion_mismatch | %d | 同一缩写对应多个全称 |" % by_issue["expansion_mismatch"],
          "| case_variant | %d | 同一词大小写不一致 |" % by_issue["case_variant"],
          "| hyphen_variant | %d | 连字符与合写混用 |" % by_issue["hyphen_variant"],
          "| bilingual_pair | %d | 中英术语配对需确认 |" % by_issue["bilingual_pair"],
          "| repeated_phrase | %d | 高频词组，需定唯一写法 |" % by_issue["repeated_phrase"],
          "", "共 %d 条待裁定。请在 `terms.csv` 中填写 `canonical`，" % len(rows),
          "并把确认无误的行 `status` 改为 `locked`；不处理的写 `waived` 并注明原因。", ""]
    open(os.path.join(args.work, "term_report.md"), "w", encoding="utf-8", newline="\n").write("\n".join(md))

    print("OK  terms.csv rows=%d  (%s)" % (len(rows), dict(by_issue)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
