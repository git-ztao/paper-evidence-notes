#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Domain integrity gates for introduction / related-work writing.

Two gates, mirroring the staged integrity-gate pattern used by high-star
academic Skill collections:

  prewrite   Gate A: is the comparison matrix complete and evidence-backed
             before any prose is written?
  postwrite  Gate B: does the finished draft actually follow from that
             matrix, and does every claim have a real anchor?

Every blocking failure carries a stable ``code`` so the Agent knows exactly
which step to revisit. Nothing here calls the network, needs third-party
packages, or writes outside the paths it is given. All exceptions are
contained: the command always prints a JSON report and exits 0.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

GENERIC_FRAMING = [
    "in recent years", "widely studied", "attracts increasing attention",
    "has attracted much attention", "play an important role", "plays an important role",
    "近年来受到广泛关注", "近年来", "具有重要意义", "备受关注", "广泛关注",
]
OVERCLAIM = [
    "for the first time", "the first to", "首次", "首创", "首次提出",
    "significantly outperforms", "显著优于", "全面超越", "state-of-the-art without",
]
SECTION_MARKERS = {
    "background": ["研究背景", "background", "introduction", "引言背景"],
    "related_work": ["相关工作", "related work", "literature review", "研究现状"],
    "gap": ["研究空白", "research gap", "gap", "问题与空白"],
    "contribution": ["本文贡献", "贡献", "contribution", "our contribution"],
}
WORK_FIELDS = [
    "work_id", "authors", "year", "venue_source", "route", "problem",
    "method", "data_or_setting", "conclusion", "limitation",
    "source_id", "quote",
]
COMPARE_DIMENSIONS = ["problem", "method", "data_or_setting", "conclusion", "limitation"]
GAP_FIELDS = ["observed_limitation", "supported_by", "inferred_gap", "addressed_by"]
CONTRIB_FIELDS = ["claim", "evidence_location", "source_id", "scope_limit"]
ANCHOR_FIELDS = ["anchor_id", "claim", "source_id", "paragraph_id", "location", "quote", "status"]
UNCERTAIN = {"unverified", "blocked", "not_reported", "conflict"}


def norm(text: Any) -> str:
    """Whitespace-insensitive, case-insensitive comparison key."""
    return re.sub(r"\s+", "", str(text or "")).lower()


def read_json(path: str | None, default: Any) -> tuple[Any, str | None]:
    if not path:
        return default, "not supplied"
    try:
        p = Path(path)
        if not p.is_file():
            return default, "file not found: " + path
        return json.loads(p.read_text(encoding="utf-8")), None
    except Exception as exc:  # noqa: BLE001 - deliberate containment
        return default, "unreadable JSON (%s): %s" % (type(exc).__name__, path)


def read_text(path: str | None) -> tuple[str, str | None]:
    if not path:
        return "", "not supplied"
    try:
        p = Path(path)
        if not p.is_file():
            return "", "file not found: " + path
        return p.read_text(encoding="utf-8", errors="replace"), None
    except Exception as exc:  # noqa: BLE001
        return "", "unreadable text (%s): %s" % (type(exc).__name__, path)


class Gate:
    def __init__(self, stage: str):
        self.stage = stage
        self.checks: list[dict] = []
        self.blocking: list[dict] = []
        self.warnings: list[str] = []
        self.coverage: dict = {}

    def add(self, cid: str, ok: bool, detail: str = "", code: str | None = None) -> None:
        self.checks.append({"id": cid, "pass": bool(ok), "detail": detail})
        if not ok and code:
            self.blocking.append({"code": code, "check": cid, "detail": detail})

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def report(self) -> dict:
        return {
            "stage": self.stage,
            "passed": not self.blocking,
            "blocking": self.blocking,
            "warnings": self.warnings,
            "checks": self.checks,
            "coverage": self.coverage,
            "note": "Local domain gate only; this is not an official score.",
        }


def index_blocks(blocks: Any) -> dict:
    """Build a searchable index over real discovered source blocks."""
    items = blocks if isinstance(blocks, list) else (blocks.get("blocks", []) if isinstance(blocks, dict) else [])
    source_ids = set()
    corpus_parts = []
    quotes = set()
    for b in items:
        if not isinstance(b, dict):
            continue
        sid = str(b.get("source_id") or "")
        if sid:
            source_ids.add(sid)
        text = str(b.get("text") or "")
        if text:
            corpus_parts.append(norm(text))
            quotes.add(norm(text))
    return {
        "available": bool(items),
        "source_ids": source_ids,
        "corpus": "".join(corpus_parts),
        "quotes": quotes,
        "count": len(items),
    }


def quote_found(quote: Any, index: dict) -> bool:
    q = norm(quote)
    if not q:
        return False
    if not index["available"]:
        return False
    return q in index["corpus"]


def prewrite(matrix: Any, blocks: Any) -> dict:
    g = Gate("prewrite")
    index = index_blocks(blocks)
    if not index["available"]:
        g.warn("No source blocks supplied; quote-to-source verification is skipped for this run.")

    if not isinstance(matrix, dict):
        g.add("matrix.is_object", False, "related_work_matrix.json must be a JSON object", "fabricated_reference")
        return g.report()

    basis = str(matrix.get("grouping_basis") or "").strip()
    g.add("matrix.grouping_basis", bool(basis), "must state the dimension used to group works", "gap_not_derived")
    works = matrix.get("works", [])
    if not isinstance(works, list):
        works = []
    g.add("matrix.min_works", len(works) >= 2, "found=%d min=2" % len(works), "gap_not_derived")
    g.coverage["works"] = len(works)

    seen_ids = set()
    for i, row in enumerate(works):
        if not isinstance(row, dict):
            g.add("work[%d].is_object" % i, False, "row is not an object", "fabricated_reference")
            continue
        wid = str(row.get("work_id") or "")
        if wid:
            seen_ids.add(wid)
        for field in WORK_FIELDS:
            val = row.get(field)
            ok = bool(val) if not isinstance(val, list) else bool(val)
            g.add("work[%d].%s" % (i, field), ok, "missing or empty" if not ok else "",
                  None if ok else "incomplete_schema")
        # Evidence anchor: every row must point at real material.
        sid = str(row.get("source_id") or "")
        if sid and index["available"] and sid not in index["source_ids"]:
            g.add("work[%d].source_exists" % i, False, sid, "fabricated_reference")
        quote = row.get("quote")
        if index["available"] and not quote_found(quote, index):
            g.add("work[%d].quote_in_source" % i, False, "quote not found in discovered blocks", "claim_not_supported")

    # Five elements: at least three comparison dimensions must be populated
    # across the whole matrix, otherwise it is a list of abstracts, not a comparison.
    dim_scores = {}
    for dim in COMPARE_DIMENSIONS:
        dim_scores[dim] = sum(1 for r in works if isinstance(r, dict) and str(r.get(dim) or "").strip())
    active_dims = [d for d, n in dim_scores.items() if n >= 2]
    g.coverage["comparison_dimensions"] = dim_scores
    g.add("matrix.common_dimensions", len(active_dims) >= 3,
          "dimensions populated on >=2 works: %s" % ",".join(active_dims), "gap_not_derived")
    routes = {str(r.get("route") or "") for r in works if isinstance(r, dict) and r.get("route")}
    g.add("matrix.route_coverage", len(routes) >= 1, "distinct method routes=%d" % len(routes))
    years = [str(r.get("year") or "") for r in works if isinstance(r, dict)]
    g.coverage["years"] = years
    g.add("matrix.metadata_present", all(y.strip() for y in years), "every work needs author/year/source", "metadata_mismatch")

    # Generic framing in matrix conclusion/limitation is a quality smell.
    joined = " ".join(str(r.get("conclusion") or "") + " " + str(r.get("problem") or "")
                      for r in works if isinstance(r, dict)).lower()
    hits = [p for p in GENERIC_FRAMING if p in joined]
    g.add("matrix.no_generic_framing", not hits, "hits=%s" % hits, "generic_framing")
    return g.report()


def postwrite(matrix: Any, gap_map: Any, evidence: Any, draft: str, blocks: Any) -> dict:
    g = Gate("postwrite")
    index = index_blocks(blocks)
    if not index["available"]:
        g.warn("No source blocks supplied; quote verification is skipped for this run.")
    pre = prewrite(matrix, blocks)
    for b in pre["blocking"]:
        g.blocking.append(b)
    for c in pre["checks"]:
        g.checks.append(c)
    for w in pre["warnings"]:
        g.warn(w)
    g.coverage.update(pre.get("coverage", {}))

    works = matrix.get("works", []) if isinstance(matrix, dict) else []
    work_ids = {str(r.get("work_id") or "") for r in works if isinstance(r, dict)}
    limitations = {str(r.get("work_id") or ""): norm(r.get("limitation") or "")
                   for r in works if isinstance(r, dict)}

    # ---- four required sections -------------------------------------------
    low = draft.lower()
    for key, markers in SECTION_MARKERS.items():
        hit = any(m.lower() in low for m in markers)
        g.add("draft.section." + key, hit, "missing section marker: %s" % key, "missing_section")
    g.add("draft.nonempty", len(draft.strip()) >= 200, "draft length=%d chars" % len(draft.strip()))

    hits = [p for p in GENERIC_FRAMING if p in low]
    g.add("draft.no_generic_framing", not hits, "hits=%s" % hits, "generic_framing")
    over = [p for p in OVERCLAIM if p in low]
    if over:
        # Overclaim is only acceptable when an explicit evidence anchor sits nearby.
        anchored = bool(re.search(r"\[[WE]\d+\]", draft))
        g.add("draft.overclaim_evidenced", anchored,
              "overclaim phrases=%s; add [W#]/[E#] anchors or remove" % over,
              None if anchored else "contribution_unbacked")
    anchors_in_draft = re.findall(r"\[([WE]\d+)\]", draft)
    g.coverage["draft_anchors"] = sorted(set(anchors_in_draft))
    g.add("draft.has_anchors", bool(anchors_in_draft), "count=%d" % len(anchors_in_draft), "anchorless")

    # ---- gap derivation chain ---------------------------------------------
    gaps = gap_map.get("gap_chain", []) if isinstance(gap_map, dict) else []
    if not isinstance(gaps, list):
        gaps = []
    g.add("gap.nonempty", len(gaps) >= 1, "gap_chain entries=%d" % len(gaps), "gap_not_derived")
    g.coverage["gaps"] = len(gaps)
    for i, gap in enumerate(gaps):
        if not isinstance(gap, dict):
            continue
        for field in GAP_FIELDS:
            ok = bool(gap.get(field))
            g.add("gap[%d].%s" % (i, field), ok, "missing or empty" if not ok else "",
                  None if ok else "incomplete_schema")
        supported = gap.get("supported_by", [])
        supported = supported if isinstance(supported, list) else [supported]
        known = [w for w in supported if str(w) in work_ids]
        g.add("gap[%d].supported_by_known" % i, len(known) >= 2,
              "known=%s min=2 distinct existing works" % known, "gap_not_derived")
        # The stated limitation must actually echo the cited works' limitations.
        observed = norm(gap.get("observed_limitation"))
        if observed and limitations:
            overlap = any(observed and (observed in lim or lim in observed or
                          bool(set(re.findall(r"[\w\u4e00-\u9fff]{3,}", observed)) &
                               set(re.findall(r"[\w\u4e00-\u9fff]{3,}", lim))))
                          for w, lim in limitations.items() if w in known and lim)
            g.add("gap[%d].limitation_traced" % i, overlap,
                  "observed_limitation must restate a cited work's limitation", "gap_not_derived")
        addr = str(gap.get("addressed_by") or "")
        g.add("gap[%d].addressed" % i, bool(addr.strip()),
              "must say how this study fills the gap", "gap_not_derived")

    # ---- contribution <-> evidence ----------------------------------------
    contribs = gap_map.get("contributions", []) if isinstance(gap_map, dict) else []
    if not isinstance(contribs, list):
        contribs = []
    g.add("contribution.nonempty", len(contribs) >= 1,
          "contributions=%d" % len(contribs), "contribution_unbacked")
    g.coverage["contributions"] = len(contribs)
    for i, c in enumerate(contribs):
        if not isinstance(c, dict):
            continue
        for field in CONTRIB_FIELDS:
            ok = bool(c.get(field))
            g.add("contribution[%d].%s" % (i, field), ok, "missing or empty" if not ok else "",
                  None if ok else "incomplete_schema")
        loc = str(c.get("evidence_location") or "")
        sid = str(c.get("source_id") or "")
        status = str(c.get("status") or "").lower()
        if status in UNCERTAIN:
            g.warn("contribution[%d] is %s; excluded from hard evidence requirement" % (i, status))
            continue
        if index["available"] and sid and sid not in index["source_ids"]:
            g.add("contribution[%d].source_exists" % i, False, sid, "fabricated_reference")
        # A bare claim like "improves performance" with no table/section locator
        # is not a verifiable contribution. A free-text string such as
        # "somewhere" or "our results" must NOT pass on length alone.
        locator_pattern = (
            r"(table|fig(?:ure)?|section|sec\.|algorithm|eq(?:uation)?|"
            r"表|图|第[\d\.]+|节|公式|算法|式|附录|appendix|line|row)"
            r"\s*[\d\.\-A-Za-z]*"
            r"|\b[PE]\d{4}\b"
            r"|\b[\w\-]+\.(?:md|tex|pdf|txt|json)\s*:"
        )
        has_locator = bool(re.search(locator_pattern, loc, re.I))
        g.add("contribution[%d].evidence_locator" % i, has_locator,
              "evidence_location='%s' must point at method/table/figure/result" % loc,
              "contribution_unbacked")
        g.add("contribution[%d].scope_limit" % i, bool(str(c.get("scope_limit") or "").strip()),
              "state where the claim does NOT generalise", "contribution_unbacked")

    # ---- claim-level anchors (the core integrity gate) ---------------------
    anchors = evidence.get("anchors", []) if isinstance(evidence, dict) else []
    if not isinstance(anchors, list):
        anchors = []
    g.add("anchor.nonempty", len(anchors) >= 3, "anchors=%d min=3" % len(anchors), "anchorless")
    g.coverage["anchors"] = len(anchors)
    for i, a in enumerate(anchors):
        if not isinstance(a, dict):
            continue
        for field in ANCHOR_FIELDS:
            ok = bool(a.get(field))
            g.add("anchor[%d].%s" % (i, field), ok, "missing or empty" if not ok else "",
                  None if ok else "incomplete_schema")
        status = str(a.get("status") or "").lower()
        if status in UNCERTAIN:
            g.warn("anchor[%d] is %s; excluded from quote requirement" % (i, status))
            continue
        if index["available"] and not quote_found(a.get("quote"), index):
            g.add("anchor[%d].quote_in_source" % i, False,
                  "quote must appear verbatim (modulo whitespace) in a real source block",
                  "claim_not_supported")
        sid = str(a.get("source_id") or "")
        if index["available"] and sid and sid not in index["source_ids"]:
            g.add("anchor[%d].source_exists" % i, False, sid, "fabricated_reference")

    # Every [W#]/[E#] marker in the prose must resolve to a real matrix row
    # or a real evidence anchor; unresolved markers are silent invented citations.
    anchor_ids = {str(a.get("anchor_id") or "") for a in anchors if isinstance(a, dict)}
    resolvable = anchor_ids | work_ids
    dangling = [x for x in anchors_in_draft if x not in resolvable]
    g.add("draft.anchors_resolve", not dangling, "dangling=%s" % dangling, "anchorless")
    return g.report()


def selftest() -> dict:
    """Synthetic positive and negative cases. Never an official case result."""
    blocks = [
        {"source_id": "p1.md", "paragraph_id": "p0001",
         "text": "Graph networks use message passing and are limited to small graphs under 100 nodes."},
        {"source_id": "p2.md", "paragraph_id": "p0001",
         "text": "Transformer encoders scale to long sequences but require large labelled datasets."},
        {"source_id": "own.md", "paragraph_id": "p0001",
         "text": "Our method evaluates condition X on Table 2 with 1,000-node graphs."},
    ]
    def row(wid, lim, quote):
        return {"work_id": wid, "authors": "A. Author", "year": "2024",
                "venue_source": "NeurIPS", "route": "graph" if wid == "W1" else "transformer",
                "problem": "scalability", "method": "message passing" if wid == "W1" else "attention",
                "data_or_setting": "small graphs" if wid == "W1" else "long sequences",
                "conclusion": "limited scale", "limitation": lim,
                "source_id": "p1.md" if wid == "W1" else "p2.md", "quote": quote}
    matrix = {"grouping_basis": "method route",
              "works": [row("W1", "limited to small graphs under 100 nodes",
                            "Graph networks use message passing and are limited to small graphs under 100 nodes."),
                        row("W2", "require large labelled datasets",
                            "Transformer encoders scale to long sequences but require large labelled datasets.")]}
    gap = {"gap_chain": [{"observed_limitation": "limited to small graphs under 100 nodes",
                          "supported_by": ["W1", "W2"],
                          "inferred_gap": "no evaluation on 1,000-node graphs without large labels",
                          "addressed_by": "we evaluate condition X on 1,000-node graphs"}],
           "contributions": [{"claim": "we evaluate 1,000-node graphs",
                              "evidence_location": "Table 2", "source_id": "own.md",
                              "scope_limit": "only condition X"}]}
    ev = {"anchors": [
        {"anchor_id": "E1", "claim": "graph methods are limited to small graphs",
         "source_id": "p1.md", "paragraph_id": "p0001", "location": "p1.md:p0001",
         "quote": "Graph networks use message passing and are limited to small graphs under 100 nodes.",
         "status": "reported"},
        {"anchor_id": "E2", "claim": "transformers need large labelled datasets",
         "source_id": "p2.md", "paragraph_id": "p0001", "location": "p2.md:p0001",
         "quote": "Transformer encoders scale to long sequences but require large labelled datasets.",
         "status": "reported"},
        {"anchor_id": "E3", "claim": "our evaluation covers 1,000-node graphs",
         "source_id": "own.md", "paragraph_id": "p0001", "location": "own.md:p0001",
         "quote": "Our method evaluates condition X on Table 2 with 1,000-node graphs.",
         "status": "reported"},
    ]}
    draft = "\n".join([
        "## 研究背景 Background", "Scaling graph learning to large graphs remains an open problem. " * 6,
        "## 相关工作 Related Work", "Two method routes dominate. [W1] [W2] " * 5,
        "## 研究空白 Research Gap", "Both routes fail on large graphs without large labels. [E1] [E2] " * 5,
        "## 本文贡献 Contributions", "We report Table 2 results on 1,000-node graphs. [E3] " * 5,
    ])
    good = postwrite(matrix, gap, ev, draft, blocks)
    assert good["passed"], json.dumps(good["blocking"], ensure_ascii=False, indent=2)

    # Negative injection: a fabricated quote must be caught.
    bad_ev = json.loads(json.dumps(ev))
    bad_ev["anchors"][0]["quote"] = "This sentence was invented and appears nowhere."
    bad = postwrite(matrix, gap, bad_ev, draft, blocks)
    assert not bad["passed"], "negative case should be blocked"
    assert any(b["code"] == "claim_not_supported" for b in bad["blocking"]), bad["blocking"]

    # Negative injection: generic framing must be caught.
    bad_draft = draft + "\nIn recent years this topic has attracted increasing attention."
    bad2 = postwrite(matrix, gap, ev, bad_draft, blocks)
    assert not bad2["passed"] and any(b["code"] == "generic_framing" for b in bad2["blocking"]), bad2["blocking"]

    # Negative injection: gap not grounded in two works must be caught.
    bad_gap = json.loads(json.dumps(gap))
    bad_gap["gap_chain"][0]["supported_by"] = ["W1"]
    bad3 = postwrite(matrix, bad_gap, ev, draft, blocks)
    assert not bad3["passed"] and any(b["code"] == "gap_not_derived" for b in bad3["blocking"]), bad3["blocking"]

    return {"selftest": "passed", "synthetic_only": True,
            "cases": {"positive": "passed", "fabricated_quote": "blocked",
                      "generic_framing": "blocked", "ungrounded_gap": "blocked"},
            "positive_checks": len(good["checks"]),
            "negative_blocking_codes": sorted({b["code"] for b in bad["blocking"] + bad2["blocking"] + bad3["blocking"]})}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true",
                    help="run the bundled synthetic positive/negative gate tests")
    sub = ap.add_subparsers(dest="command")
    p = sub.add_parser("prewrite")
    p.add_argument("--matrix"); p.add_argument("--blocks"); p.add_argument("--report")
    p = sub.add_parser("postwrite")
    p.add_argument("--matrix"); p.add_argument("--gap-map"); p.add_argument("--evidence")
    p.add_argument("--draft"); p.add_argument("--blocks"); p.add_argument("--report")
    sub.add_parser("selftest")
    args = ap.parse_args()

    try:
        if args.command == "selftest" or getattr(args, "selftest", False) or not args.command:
            result: Any = selftest()
        elif args.command == "prewrite":
            matrix, e1 = read_json(args.matrix, {})
            blocks, e2 = read_json(args.blocks, [])
            for e in (e1, e2):
                if e:
                    # Missing optional index is a warning, not a crash.
                    pass
            result = prewrite(matrix, blocks)
        else:
            matrix, _ = read_json(args.matrix, {})
            gap_map, _ = read_json(args.gap_map, {})
            evidence, _ = read_json(args.evidence, {})
            blocks, _ = read_json(args.blocks, [])
            draft, _ = read_text(args.draft)
            result = postwrite(matrix, gap_map, evidence, draft, blocks)
        if getattr(args, "report", None):
            try:
                rp = Path(args.report)
                rp.parent.mkdir(parents=True, exist_ok=True)
                rp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except Exception:
                pass  # reporting is best-effort; never break the run
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:  # noqa: BLE001 - hard containment for evaluation sandboxes
        print(json.dumps({"stage": args.command or "selftest", "passed": False,
                          "blocking": [{"code": "runtime_error", "check": "specialist",
                                        "detail": "%s: %s" % (type(exc).__name__, exc)}],
                          "warnings": ["The checker failed; keep the honest partial result and do not claim success."],
                          "checks": [], "coverage": {}}, ensure_ascii=False, indent=2))
        return 0


if __name__ == "__main__":
    sys.exit(main())
