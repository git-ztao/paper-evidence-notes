#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fail-closed evidence gates for introduction and related-work writing.

The checker verifies structure, exact source-scoped spans, cross-references,
section/claim coverage, and unresolved states. It does not claim that substring
matching proves semantic support; reports therefore include manual_review.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

VERSION = "3.0.0"
WORK_FIELDS = [
    "work_id", "title", "authors", "year", "venue_source", "route", "problem",
    "method", "data_or_setting", "conclusion", "limitation", "source_id",
    "paragraph_id", "location", "quote", "metadata_paragraph_id", "metadata_quote",
    "conclusion_paragraph_id", "conclusion_quote", "limitation_paragraph_id",
    "limitation_quote", "status",
]
GAP_FIELDS = [
    "gap_id", "gap_type", "observed_limitation", "supported_by",
    "inference_rationale", "inferred_gap", "addressed_by", "scope_limit", "status",
]
CONTRIB_FIELDS = [
    "contribution_id", "claim", "evidence_location", "source_id", "paragraph_id",
    "location", "quote", "scope_limit", "result_type", "status",
]
ANCHOR_FIELDS = [
    "anchor_id", "claim_id", "section", "claim", "draft_sentence", "source_id",
    "paragraph_id", "location", "quote", "status",
]
STATUSES = {"reported", "inferred", "not_reported", "conflict", "unverified", "partial", "blocked"}
UNRESOLVED = {"not_reported", "conflict", "unverified", "partial", "blocked"}
GAP_TYPES = {"shared_limitation", "single_limitation", "conflicting_findings", "uncovered_setting"}
RESULT_TYPES = {"method", "experiment", "theoretical", "resource"}
ROLES = {"background", "related_work", "gap", "contribution"}
DEFAULT_HEADINGS = {
    "background": ["研究背景", "引言", "background", "introduction"],
    "related_work": ["相关工作", "研究现状", "related work", "literature review"],
    "gap": ["研究空白", "研究缺口", "research gap", "research gaps"],
    "contribution": ["本文贡献", "主要贡献", "contributions", "our contributions"],
}
GENERIC = [
    "in recent years", "attracted increasing attention", "attracted much attention",
    "widely studied", "plays an important role", "近年来受到广泛关注", "近年来", "备受关注", "具有重要意义",
]
OVERCLAIM = ["for the first time", "the first to", "significantly outperforms", "state-of-the-art",
             "首次", "首创", "显著优于", "全面超越", "最优"]
UNKNOWN = {"", "unknown", "n/a", "na", "未知", "未报告", "不清楚"}


def norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def compact(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def is_unknown(value: Any) -> bool:
    return norm(value) in UNKNOWN


def scalar_fields(g: Gate, cid: str, obj: dict, fields: list[str]) -> None:
    for field in fields:
        if field in obj and not isinstance(obj.get(field), str):
            g.add(cid + "." + field + "_string", False, "must be a JSON string", "incomplete_schema")


def id_pattern(g: Gate, cid: str, value: Any, prefix: str) -> None:
    g.add(cid, bool(re.fullmatch(prefix + r"\d+", str(value or ""))),
          "expected %s<positive integer>, got %s" % (prefix, value), "incomplete_schema")


def exact_title_in_metadata(title: Any, metadata: Any) -> bool:
    title_text, metadata_text = str(title or "").strip(), str(metadata or "").strip()
    if not title_text:
        return False
    # Titles must occupy a complete metadata segment, not a short substring of a longer title.
    pattern = r"(?:^|[.|\n]\s*)" + re.escape(title_text) + r"(?:\s*[.|\n]|$)"
    return bool(re.search(pattern, metadata_text, re.I))


def numbers(value: Any) -> set[str]:
    tokens = re.findall(r"(?<![A-Za-z])\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?", str(value or ""))
    return {token.strip(",").replace(",", "").lower() for token in tokens if token.strip(",")}


def identifier_in_metadata(identifier: Any, metadata: Any) -> bool:
    target = str(identifier or "").strip()
    if not target:
        return False
    for raw_token in re.split(r"\s+", str(metadata or "")):
        token = raw_token.strip("<>[](){}\"'").rstrip(".,;")
        candidates = [token]
        if token.lower().startswith("doi:"):
            candidates.append(token[4:])
        if "doi.org/" in token.lower():
            candidates.append(token[token.lower().index("doi.org/") + 8:])
        if target in candidates:
            return True
    return False


class Gate:
    def __init__(self, stage: str):
        self.stage = stage
        self.checks: list[dict] = []
        self.blocking: list[dict] = []
        self.warnings: list[str] = []
        self.coverage: dict = {}

    def add(self, cid: str, ok: bool, detail: str = "", code: Optional[str] = None) -> None:
        self.checks.append({"id": cid, "pass": bool(ok), "detail": detail})
        if not ok and code:
            self.blocking.append({"code": code, "check": cid, "detail": detail})

    def report(self) -> dict:
        return {
            "schema_version": VERSION,
            "stage": self.stage,
            "passed": not self.blocking,
            "success_eligible": not self.blocking,
            "blocking": self.blocking,
            "warnings": self.warnings,
            "checks": self.checks,
            "coverage": self.coverage,
            "manual_review": [
                "Read each paraphrase beside its exact span for semantic support, polarity, units, conditions, and claim strength.",
                "Confirm that selected key/recent works are representative of the supplied corpus; IDs alone cannot prove coverage.",
                "Confirm that each inferred gap follows from the recorded limitations and is not broadened beyond their common scope.",
            ],
            "note": "Local structural/evidence gate only; not an official score or a substitute for semantic review.",
        }


def read_json(path: Optional[str], default: Any) -> tuple[Any, Optional[str]]:
    if not path:
        return default, "not supplied"
    try:
        p = Path(path)
        if not p.is_file():
            return default, "file not found: " + path
        return json.loads(p.read_text(encoding="utf-8")), None
    except Exception as exc:
        return default, "unreadable JSON (%s): %s" % (type(exc).__name__, path)


def read_text(path: Optional[str]) -> tuple[str, Optional[str]]:
    if not path:
        return "", "not supplied"
    try:
        p = Path(path)
        if not p.is_file():
            return "", "file not found: " + path
        return p.read_text(encoding="utf-8"), None
    except Exception as exc:
        return "", "unreadable text (%s): %s" % (type(exc).__name__, path)


def index_blocks(blocks: Any) -> dict:
    items = blocks if isinstance(blocks, list) else (blocks.get("blocks", []) if isinstance(blocks, dict) else [])
    by_key: dict[tuple[str, str], dict] = {}
    duplicates: list[str] = []
    source_ids: set[str] = set()
    valid_count = 0
    for b in items:
        if not isinstance(b, dict):
            continue
        sid, pid = str(b.get("source_id") or ""), str(b.get("paragraph_id") or "")
        text = str(b.get("text") or "")
        if not sid or not pid or not text.strip():
            continue
        valid_count += 1
        source_ids.add(sid)
        key = (sid, pid)
        if key in by_key:
            duplicates.append("%s:%s" % key)
        else:
            by_key[key] = b
    return {"available": bool(by_key), "by_key": by_key, "source_ids": source_ids,
            "duplicates": duplicates, "count": valid_count}


def check_span(g: Gate, cid: str, obj: dict, index: dict, source_id: Optional[str] = None,
               paragraph_field: str = "paragraph_id", quote_field: str = "quote",
               location_field: Optional[str] = "location") -> bool:
    sid = source_id if source_id is not None else str(obj.get("source_id") or "")
    pid = str(obj.get(paragraph_field) or "")
    quote = str(obj.get(quote_field) or "")
    if not index["available"]:
        g.add(cid, False, "no readable source blocks", "missing_corpus")
        return False
    block = index["by_key"].get((sid, pid))
    if block is None:
        g.add(cid, False, "unknown source/paragraph: %s:%s" % (sid, pid), "evidence_locator_mismatch")
        return False
    found = bool(quote.strip()) and compact(quote) in compact(block.get("text"))
    g.add(cid, found, "quote must occur inside the declared source block", "claim_not_supported")
    if location_field:
        expected = str(block.get("location") or "")
        actual = str(obj.get(location_field) or "")
        location_ok = bool(actual) and (not expected or actual == expected)
        g.add(cid + ".location", location_ok,
              "expected='%s' actual='%s'" % (expected, actual), "evidence_locator_mismatch")
    return found


def check_status(g: Gate, cid: str, obj: dict) -> None:
    status = norm(obj.get("status"))
    g.add(cid + ".status_enum", status in STATUSES, status, "incomplete_schema")
    if status in UNRESOLVED:
        g.add(cid + ".resolved", False,
              "unresolved entries require partial status and uncertainty_id=" + str(obj.get("uncertainty_id") or ""),
              "unresolved_status")
        g.add(cid + ".uncertainty_id", bool(str(obj.get("uncertainty_id") or "").strip()),
              "name the propagated uncertainty", "incomplete_schema")


def check_numbers(g: Gate, cid: str, paraphrase: Any, quote: Any) -> None:
    extra = sorted(numbers(paraphrase) - numbers(quote))
    g.add(cid, not extra, "numbers absent from supporting quote: %s" % extra, "numeric_mismatch")


def prewrite(matrix: Any, blocks: Any) -> dict:
    g = Gate("prewrite")
    index = index_blocks(blocks)
    g.add("corpus.nonempty", index["available"], "readable source blocks required", "missing_corpus")
    g.add("corpus.unique_paragraph_ids", not index["duplicates"], str(index["duplicates"]), "evidence_locator_mismatch")
    if not isinstance(matrix, dict):
        g.add("matrix.is_object", False, "matrix must be an object", "incomplete_schema")
        return g.report()

    basis = str(matrix.get("grouping_basis") or "").strip()
    g.add("matrix.grouping_basis", bool(basis), "state the comparison dimension", "incomplete_schema")
    style = norm(matrix.get("citation_style") or "numeric")
    g.add("matrix.citation_style", style in {"numeric", "author-year", "latex"}, style, "unsupported_citation_style")

    works = matrix.get("works", [])
    works = works if isinstance(works, list) else []
    g.add("matrix.min_works", len(works) >= 2, "found=%d min=2" % len(works), "incomplete_coverage")
    work_ids: list[str] = []
    paper_identities: dict[str, str] = {}
    for i, row in enumerate(works):
        cid = "work[%d]" % i
        if not isinstance(row, dict):
            g.add(cid + ".is_object", False, "row must be an object", "incomplete_schema")
            continue
        for field in WORK_FIELDS:
            present = field in row and isinstance(row.get(field), str) and bool(row.get(field).strip())
            g.add(cid + "." + field, present, "nonempty JSON string required", None if present else "incomplete_schema")
        scalar_fields(g, cid, row, WORK_FIELDS + ["doi_or_url", "uncertainty_id"])
        wid = str(row.get("work_id") or "")
        id_pattern(g, cid + ".work_id_namespace", wid, "W")
        work_ids.append(wid)
        identifier_key = compact(row.get("doi_or_url"))
        if norm(row.get("doi_or_url")) in UNKNOWN or norm(row.get("doi_or_url")) == "not supplied":
            identifier_key = ""
        paper_identities[wid] = ("doi:" + identifier_key) if identifier_key else (
            "title:" + compact(row.get("title")) + "|authors:" + compact(row.get("authors")) +
            "|year:" + compact(row.get("year")))
        check_status(g, cid, row)
        metadata_ok = not any(is_unknown(row.get(k)) for k in ("title", "authors", "year", "venue_source"))
        g.add(cid + ".metadata_known", metadata_ok,
              "unknown metadata must not be presented as verified", "metadata_mismatch")
        sid = str(row.get("source_id") or "")
        check_span(g, cid + ".method_span", row, index)
        check_span(g, cid + ".metadata_span", row, index, sid, "metadata_paragraph_id", "metadata_quote", None)
        check_span(g, cid + ".conclusion_span", row, index, sid, "conclusion_paragraph_id", "conclusion_quote", None)
        check_span(g, cid + ".limitation_span", row, index, sid, "limitation_paragraph_id", "limitation_quote", None)
        year = str(row.get("year") or "")
        g.add(cid + ".year_format", bool(re.fullmatch(r"\d{4}", year)),
              "year must be exactly four digits", "metadata_mismatch")
        if norm(year) not in UNKNOWN:
            g.add(cid + ".year_in_metadata", bool(re.search(r"(?<!\d)" + re.escape(year) + r"(?!\d)", str(row.get("metadata_quote") or ""))),
                  "exact year token must appear in metadata_quote", "metadata_mismatch")
        if not is_unknown(row.get("title")):
            g.add(cid + ".title_in_metadata", exact_title_in_metadata(row.get("title"), row.get("metadata_quote")),
                  "title must occupy a complete metadata segment", "metadata_mismatch")
        metadata_text = str(row.get("metadata_quote") or "")
        author_title_pattern = re.escape(str(row.get("authors") or "")) + r"\s*[.|\n]\s*" + re.escape(str(row.get("title") or ""))
        g.add(cid + ".authors_in_metadata", bool(re.search(author_title_pattern, metadata_text, re.I)),
              "full authors segment must immediately precede the title in metadata_quote", "metadata_mismatch")
        venue_text = str(row.get("venue_source") or "")
        venue_pattern = re.escape(venue_text) + (r"\s*(?:[.|\n]|$)" if year in venue_text else
                                                   r"\s+" + re.escape(year) + r"\s*(?:[.|\n]|$)")
        g.add(cid + ".venue_in_metadata", bool(re.search(venue_pattern, metadata_text, re.I)),
              "full venue and year must occupy the metadata segment", "metadata_mismatch")
        identifier = str(row.get("doi_or_url") or "not supplied")
        if norm(identifier) not in UNKNOWN and norm(identifier) != "not supplied":
            g.add(cid + ".identifier_in_metadata", identifier_in_metadata(identifier, row.get("metadata_quote")),
                  "supplied DOI/URL must be an exact token in metadata_quote, not a prefix", "metadata_mismatch")
        check_numbers(g, cid + ".conclusion_numbers", row.get("conclusion"), row.get("conclusion_quote"))
        check_numbers(g, cid + ".limitation_numbers", row.get("limitation"), row.get("limitation_quote"))
    g.add("matrix.unique_work_ids", len(work_ids) == len(set(work_ids)) and all(work_ids),
          "work_id values must be nonempty and unique", "duplicate_id")
    g.add("matrix.unique_paper_identities", len(set(paper_identities.values())) == len(work_ids) and len(set(paper_identities.values())) >= 2,
          "the same paper cannot be duplicated to satisfy corpus/group/support minima", "duplicate_paper")

    groups = matrix.get("groups", [])
    groups = groups if isinstance(groups, list) else []
    g.add("matrix.groups_nonempty", len(groups) >= 2, "at least two comparison groups required", "incomplete_coverage")
    grouped: list[str] = []
    for i, group in enumerate(groups):
        cid = "group[%d]" % i
        if not isinstance(group, dict):
            g.add(cid + ".is_object", False, "group must be an object", "incomplete_schema")
            continue
        for field in ("group_id", "label", "work_ids", "comparison", "tradeoff"):
            g.add(cid + "." + field, bool(group.get(field)), "required", None if group.get(field) else "incomplete_schema")
        scalar_fields(g, cid, group, ["group_id", "label", "comparison", "tradeoff"])
        id_pattern(g, cid + ".group_id_namespace", group.get("group_id"), "G")
        ids = group.get("work_ids", [])
        ids = ids if isinstance(ids, list) else []
        known = [str(x) for x in ids if str(x) in set(work_ids)]
        g.add(cid + ".known_works", len(known) == len(ids) and bool(ids), str(ids), "fabricated_reference")
        grouped.extend(str(x) for x in ids)
    g.add("matrix.works_grouped_once", sorted(grouped) == sorted(work_ids),
          "every work must occur in exactly one group", "grouping_mismatch")

    coverage = matrix.get("coverage", {})
    coverage = coverage if isinstance(coverage, dict) else {}
    g.add("coverage.scope", bool(str(coverage.get("corpus_scope") or "").strip()),
          "describe the supplied corpus and selection boundary", "incomplete_coverage")
    for field in ("key_work_ids", "recent_work_ids"):
        ids = coverage.get(field, [])
        ids = ids if isinstance(ids, list) else []
        g.add("coverage." + field, bool(ids) and all(str(x) in set(work_ids) for x in ids),
              "must name existing matrix works", "incomplete_coverage")
    g.coverage.update({"works": len(works), "groups": len(groups), "citation_style": style,
                       "key_works": coverage.get("key_work_ids", []),
                       "recent_works": coverage.get("recent_work_ids", [])})
    return g.report()


def heading_map(evidence: dict) -> dict:
    configured = evidence.get("section_headings", {}) if isinstance(evidence, dict) else {}
    result = {role: list(labels) for role, labels in DEFAULT_HEADINGS.items()}
    if isinstance(configured, dict):
        for role in ROLES:
            value = configured.get(role)
            if isinstance(value, str) and value.strip():
                result[role] = [value.strip()]
    return result


def parse_sections(draft: str, evidence: dict) -> tuple[dict, list[str]]:
    headings = heading_map(evidence)
    found: list[tuple[int, str, str, int]] = []
    matches = list(re.finditer(r"(?m)^##\s+(.+?)\s*$", draft))
    for idx, match in enumerate(matches):
        raw = match.group(1).strip()
        cleaned = re.sub(r"^[\d一二三四五六七八九十]+[\.、\s]+", "", raw)
        hnorm = norm(cleaned)
        role = ""
        for candidate, labels in headings.items():
            if any(norm(label) == hnorm or norm(label) in hnorm for label in labels):
                role = candidate
                break
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(draft)
        found.append((match.start(), role, raw, start))
        if role:
            # Store temporarily using the role; duplicate detection follows.
            pass
    sections: dict = {}
    order: list[str] = []
    for pos, role, raw, start in found:
        if not role:
            continue
        next_positions = [p for p, _, _, _ in found if p > pos]
        end = min(next_positions) if next_positions else len(draft)
        if role in sections:
            sections[role] = None  # type: ignore
        else:
            sections[role] = draft[start:end].strip()
        order.append(role)
    return sections, order


def sentences(text: str) -> list[str]:
    """Split prose while keeping trailing citation markers with their sentence."""
    raw = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+|\n+", text) if s.strip()]
    result: list[str] = []
    for part in raw:
        leading = re.match(r"^((?:\[[WERC]\d+\])+)(?:\s*)(.*)$", part, re.S)
        if leading and result:
            result[-1] += leading.group(1)
            part = leading.group(2).strip()
            if not part:
                continue
        result.append(part)
    return result


def markers(text: str) -> list[str]:
    return re.findall(r"\[([WERC]\d+)\]", text)


def without_markers(text: str) -> str:
    return re.sub(r"\s*\[[WERC]\d+\]", "", text)


def postwrite(matrix: Any, gap_map: Any, evidence: Any, draft: str, blocks: Any) -> dict:
    g = Gate("postwrite")
    pre = prewrite(matrix, blocks)
    g.checks.extend(pre["checks"])
    g.blocking.extend(pre["blocking"])
    g.warnings.extend(pre["warnings"])
    g.coverage.update(pre["coverage"])
    index = index_blocks(blocks)

    works = matrix.get("works", []) if isinstance(matrix, dict) else []
    works = works if isinstance(works, list) else []
    work_by_id = {str(w.get("work_id")): w for w in works if isinstance(w, dict)}
    work_identities = {}
    for wid, work in work_by_id.items():
        doi = compact(work.get("doi_or_url"))
        has_doi = norm(work.get("doi_or_url")) not in UNKNOWN and norm(work.get("doi_or_url")) != "not supplied"
        work_identities[wid] = ("doi:" + doi) if has_doi else (
            "title:" + compact(work.get("title")) + "|authors:" + compact(work.get("authors")) +
            "|year:" + compact(work.get("year")))
    evidence = evidence if isinstance(evidence, dict) else {}
    gap_map = gap_map if isinstance(gap_map, dict) else {}
    source_roles = evidence.get("source_roles", {})
    source_roles = source_roles if isinstance(source_roles, dict) else {}
    uncertainties = evidence.get("uncertainties", [])
    if not isinstance(uncertainties, list):
        g.add("evidence.uncertainties_list", False, "uncertainties must be a JSON list", "incomplete_schema")
        uncertainties = []
    uncertainty_ids = {str(u.get("uncertainty_id")) for u in uncertainties if isinstance(u, dict) and u.get("uncertainty_id")}
    for i, item in enumerate(uncertainties):
        cid = "uncertainty[%d]" % i
        if not isinstance(item, dict) or not isinstance(item.get("uncertainty_id"), str) or not isinstance(item.get("reason"), str) \
                or not item.get("uncertainty_id") or not item.get("reason"):
            g.add(cid + ".schema", False, "uncertainty_id and reason strings required", "incomplete_schema")
            continue
        severity = item.get("severity", "blocking")
        resolved = item.get("resolved", False)
        g.add(cid + ".severity", severity in {"blocking", "info"}, str(severity), "incomplete_schema")
        g.add(cid + ".resolved_type", isinstance(resolved, bool), "resolved must be boolean", "incomplete_schema")
        if severity == "blocking" and resolved is not True:
            g.add(cid + ".resolved", False, "unresolved evidence uncertainty must force partial: " + str(item.get("uncertainty_id")),
                  "unresolved_status")

    sections, order = parse_sections(draft, evidence)
    expected_order = ["background", "related_work", "gap", "contribution"]
    for role in expected_order:
        content = sections.get(role)
        minimum = 120 if role == "related_work" else 70
        ok = isinstance(content, str) and len(compact(without_markers(content))) >= minimum
        g.add("draft.section." + role, ok, "one substantive level-2 section required", "missing_section")
    g.add("draft.section_order", order == expected_order,
          "expected=%s actual=%s" % (expected_order, order), "section_order")
    all_sentences = sentences(draft)
    seen_sentences: set[str] = set()
    duplicates: list[str] = []
    for sentence in all_sentences:
        clean = compact(without_markers(sentence))
        if len(clean) >= 30:
            if clean in seen_sentences:
                duplicates.append(clean[:80])
            seen_sentences.add(clean)
    g.add("draft.no_repeated_sentences", not duplicates, str(duplicates), "repeated_content")

    section_marker_coverage = {
        "background": bool(sections.get("background")) and any(x[0] in "WE" for x in markers(sections["background"])),
        "related_work": bool(sections.get("related_work")) and any(x[0] == "W" for x in markers(sections["related_work"])),
        "gap": bool(sections.get("gap")) and any(x[0] == "R" for x in markers(sections["gap"])),
        "contribution": bool(sections.get("contribution")) and any(x[0] == "C" for x in markers(sections["contribution"])),
    }
    for role, ok in section_marker_coverage.items():
        g.add("draft.citations." + role, ok, "section-specific evidence markers required", "anchorless")
    for role in expected_order:
        content = sections.get(role)
        if not isinstance(content, str):
            continue
        for j, sentence in enumerate(sentences(content)):
            if len(compact(without_markers(sentence))) < 20:
                continue
            g.add("draft.%s.sentence[%d].anchored" % (role, j), any(x[0] == "E" for x in markers(sentence)),
                  "every substantive assertion needs an adjacent E evidence anchor", "anchorless")
            low = sentence.lower()
            generic_hits = [p for p in GENERIC if p in low]
            if generic_hits:
                sourced = any(x[0] in "WE" for x in markers(sentence))
                g.add("draft.%s.sentence[%d].generic" % (role, j), sourced,
                      "generic framing is allowed only as a sourced substantive statement: %s" % generic_hits,
                      None if sourced else "generic_framing")
            over = [p for p in OVERCLAIM if p in low]
            if over:
                own_anchor_ids = {str(a.get("anchor_id")) for a in evidence.get("anchors", [])
                                  if isinstance(a, dict) and source_roles.get(str(a.get("source_id"))) == "own_work"}
                own_near = any(x in own_anchor_ids for x in markers(sentence))
                if any(p in over for p in ("for the first time", "the first to", "首次", "首创")):
                    own_near = own_near and any(x[0] == "W" for x in markers(sentence))
                g.add("draft.%s.sentence[%d].overclaim" % (role, j), own_near,
                      "overclaim needs adjacent own-result evidence; novelty also needs related-work citations: %s" % over,
                      None if own_near else "contribution_unbacked")

    gaps = gap_map.get("gap_chain", [])
    gaps = gaps if isinstance(gaps, list) else []
    g.add("gap.nonempty", bool(gaps), "at least one derived gap", "gap_not_derived")
    gap_ids: list[str] = []
    for i, gap in enumerate(gaps):
        cid = "gap[%d]" % i
        if not isinstance(gap, dict):
            g.add(cid + ".is_object", False, "gap must be an object", "incomplete_schema")
            continue
        for field in GAP_FIELDS:
            ok = field in gap and bool(gap.get(field))
            g.add(cid + "." + field, ok, "required", None if ok else "incomplete_schema")
        scalar_fields(g, cid, gap, [x for x in GAP_FIELDS if x != "supported_by"] + ["uncertainty_id"])
        gap_id = str(gap.get("gap_id") or "")
        id_pattern(g, cid + ".gap_id_namespace", gap_id, "R")
        gap_ids.append(gap_id)
        check_status(g, cid, gap)
        g.add(cid + ".type", gap.get("gap_type") in GAP_TYPES, str(gap.get("gap_type")), "incomplete_schema")
        supporters = gap.get("supported_by", [])
        supporters = supporters if isinstance(supporters, list) else []
        distinct = {str(s.get("work_id")) for s in supporters if isinstance(s, dict)}
        distinct_papers = {work_identities.get(wid, "unknown:" + wid) for wid in distinct}
        minimum = 1 if gap.get("gap_type") == "single_limitation" else 2
        g.add(cid + ".distinct_support", len(distinct_papers) >= minimum and len(distinct) == len(supporters),
              "distinct paper identities=%d min=%d; duplicate IDs/papers are not independent support" % (len(distinct_papers), minimum),
              "gap_not_derived")
        for j, support in enumerate(supporters):
            scid = cid + ".support[%d]" % j
            if not isinstance(support, dict):
                g.add(scid + ".is_object", False, "supporter must be an object", "incomplete_schema")
                continue
            scalar_fields(g, scid, support, ["work_id", "paragraph_id", "limitation_quote"])
            work = work_by_id.get(str(support.get("work_id")))
            if not work:
                g.add(scid + ".known_work", False, str(support.get("work_id")), "fabricated_reference")
                continue
            support_obj = {"source_id": work.get("source_id"), "paragraph_id": support.get("paragraph_id"),
                           "quote": support.get("limitation_quote")}
            check_span(g, scid + ".span", support_obj, index, str(work.get("source_id")), location_field=None)
            same = compact(support.get("limitation_quote")) == compact(work.get("limitation_quote")) and \
                str(support.get("paragraph_id")) == str(work.get("limitation_paragraph_id"))
            g.add(scid + ".matches_work_limitation", same,
                  "gap support must reuse the matrix limitation evidence", "gap_not_derived")
    g.add("gap.unique_ids", len(gap_ids) == len(set(gap_ids)) and all(gap_ids),
          "gap_id values must be nonempty and unique", "duplicate_id")

    contribs = gap_map.get("contributions", [])
    contribs = contribs if isinstance(contribs, list) else []
    g.add("contribution.nonempty", bool(contribs), "at least one contribution", "contribution_unbacked")
    contribution_ids: list[str] = []
    for i, contribution in enumerate(contribs):
        cid = "contribution[%d]" % i
        if not isinstance(contribution, dict):
            g.add(cid + ".is_object", False, "contribution must be an object", "incomplete_schema")
            continue
        for field in CONTRIB_FIELDS:
            ok = field in contribution and isinstance(contribution.get(field), str) and bool(contribution.get(field).strip())
            g.add(cid + "." + field, ok, "nonempty JSON string required", None if ok else "incomplete_schema")
        scalar_fields(g, cid, contribution, CONTRIB_FIELDS + ["uncertainty_id"])
        contribution_id = str(contribution.get("contribution_id") or "")
        id_pattern(g, cid + ".contribution_id_namespace", contribution_id, "C")
        contribution_ids.append(contribution_id)
        check_status(g, cid, contribution)
        g.add(cid + ".result_type", contribution.get("result_type") in RESULT_TYPES,
              str(contribution.get("result_type")), "incomplete_schema")
        g.add(cid + ".own_work", source_roles.get(str(contribution.get("source_id"))) == "own_work",
              "contributions must use a source explicitly registered as own_work", "contribution_unbacked")
        check_span(g, cid + ".span", contribution, index)
        check_numbers(g, cid + ".numbers", contribution.get("claim"), contribution.get("quote"))
        key = (str(contribution.get("source_id")), str(contribution.get("paragraph_id")))
        block = index["by_key"].get(key, {})
        locator = compact(contribution.get("evidence_location"))
        locator_ok = locator and (locator in compact(contribution.get("quote")) or
                                  locator in compact(block.get("section")) or locator in compact(block.get("location")))
        g.add(cid + ".locator_exists", bool(locator_ok),
              "evidence_location must occur in the own-work quote/section/location", "contribution_unbacked")
    g.add("contribution.unique_ids", len(contribution_ids) == len(set(contribution_ids)) and all(contribution_ids),
          "contribution_id values must be nonempty and unique", "duplicate_id")
    addressed_ids = []
    for i, gap in enumerate(gaps):
        if isinstance(gap, dict):
            addressed = str(gap.get("addressed_by") or "")
            addressed_ids.append(addressed)
            g.add("gap[%d].addressed_by_known" % i, addressed in set(contribution_ids),
                  addressed, "gap_not_derived")
    g.add("contribution.one_to_one_gap_link", sorted(addressed_ids) == sorted(contribution_ids),
          "each contribution must address exactly one gap and each gap exactly one contribution", "contribution_unbacked")

    anchors = evidence.get("anchors", [])
    anchors = anchors if isinstance(anchors, list) else []
    g.add("anchor.nonempty", len(anchors) >= 4, "at least one per section; found=%d" % len(anchors), "anchorless")
    anchor_ids: list[str] = []
    anchor_sections: set[str] = set()
    for i, anchor in enumerate(anchors):
        cid = "anchor[%d]" % i
        if not isinstance(anchor, dict):
            g.add(cid + ".is_object", False, "anchor must be an object", "incomplete_schema")
            continue
        for field in ANCHOR_FIELDS:
            ok = field in anchor and isinstance(anchor.get(field), str) and bool(anchor.get(field).strip())
            g.add(cid + "." + field, ok, "nonempty JSON string required", None if ok else "incomplete_schema")
        scalar_fields(g, cid, anchor, ANCHOR_FIELDS + ["uncertainty_id"])
        anchor_id = str(anchor.get("anchor_id") or "")
        id_pattern(g, cid + ".anchor_id_namespace", anchor_id, "E")
        anchor_ids.append(anchor_id)
        role = str(anchor.get("section") or "")
        anchor_sections.add(role)
        g.add(cid + ".section_enum", role in ROLES, role, "incomplete_schema")
        check_status(g, cid, anchor)
        check_span(g, cid + ".span", anchor, index)
        check_numbers(g, cid + ".numbers", anchor.get("claim"), anchor.get("quote"))
        content = sections.get(role)
        in_draft = isinstance(content, str) and compact(anchor.get("draft_sentence")) in compact(content)
        g.add(cid + ".sentence_in_declared_section", in_draft,
              "draft_sentence must occur verbatim in the declared section", "anchorless")
        aid = str(anchor.get("anchor_id") or "")
        g.add(cid + ".adjacent_marker", in_draft and aid in markers(str(anchor.get("draft_sentence"))),
              "the exact anchored sentence must contain [%s]" % aid, "anchorless")
    g.add("anchor.unique_ids", len(anchor_ids) == len(set(anchor_ids)) and all(anchor_ids),
          "anchor_id values must be nonempty and unique", "duplicate_id")
    g.add("anchor.all_sections", set(expected_order).issubset(anchor_sections),
          "background/related_work/gap/contribution each need an E anchor", "anchorless")

    # Bind the actual rendered prose, not merely the separate claim fields, to exact evidence sentences.
    for role in expected_order:
        content = sections.get(role)
        if not isinstance(content, str):
            continue
        for j, sentence in enumerate(sentences(content)):
            if len(compact(without_markers(sentence))) < 20:
                continue
            exact = [a for a in anchors if isinstance(a, dict) and a.get("section") == role and
                     compact(a.get("draft_sentence")) == compact(sentence)]
            g.add("draft.%s.sentence[%d].exact_evidence" % (role, j), bool(exact),
                  "each substantive sentence must exactly equal at least one declared draft_sentence", "anchorless")
            supporting_quotes = [str(a.get("quote") or "") for a in exact]
            for marker in markers(sentence):
                if marker.startswith("W") and marker in work_by_id:
                    work = work_by_id[marker]
                    supporting_quotes.extend(str(work.get(field) or "") for field in
                                             ("quote", "metadata_quote", "conclusion_quote", "limitation_quote"))
            extra_numbers = sorted(numbers(without_markers(sentence)) - numbers(" ".join(supporting_quotes)))
            g.add("draft.%s.sentence[%d].numbers" % (role, j), not extra_numbers,
                  "actual draft sentence numbers absent from its supporting spans: %s" % extra_numbers, "numeric_mismatch")

    all_markers = markers(draft)
    known = set(work_by_id) | set(anchor_ids) | set(gap_ids) | set(contribution_ids)
    dangling = sorted({x for x in all_markers if x not in known})
    g.add("draft.markers_resolve", not dangling, str(dangling), "anchorless")
    related_markers = markers(str(sections.get("related_work") or ""))
    g.add("draft.all_works_compared", all(wid in related_markers for wid in work_by_id),
          "every matrix work must be cited in related work", "incomplete_coverage")
    gap_markers = markers(str(sections.get("gap") or ""))
    g.add("draft.all_gaps_written", all(x in gap_markers for x in gap_ids),
          "every gap must appear in the gap section", "gap_not_derived")
    contribution_markers = markers(str(sections.get("contribution") or ""))
    g.add("draft.all_contributions_written", all(x in contribution_markers for x in contribution_ids),
          "every contribution must appear in the contribution section", "contribution_unbacked")

    # All uncertainty references must resolve to propagated records, including matrix/gap entries.
    for collection_name, collection in (("work", works), ("gap", gaps), ("contribution", contribs), ("anchor", anchors)):
        for i, obj in enumerate(collection):
            if isinstance(obj, dict) and obj.get("uncertainty_id"):
                g.add("%s[%d].uncertainty_registered" % (collection_name, i),
                      str(obj.get("uncertainty_id")) in uncertainty_ids,
                      str(obj.get("uncertainty_id")), "incomplete_schema")
    g.coverage.update({"gaps": len(gaps), "contributions": len(contribs), "anchors": len(anchors),
                       "draft_markers": sorted(set(all_markers))})
    return g.report()


def synthetic_bundle() -> dict:
    """Coherent synthetic fixture used only for regression tests and demos."""
    blocks = [
        {"source_id": "p1.md", "paragraph_id": "p0001", "location": "p1.md:p0001", "page": 1, "section": "",
         "text": "A. Author and B. Author. Message Passing at Scale. NeurIPS 2024."},
        {"source_id": "p1.md", "paragraph_id": "p0002", "location": "p1.md:p0002", "page": 1, "section": "",
         "text": "Graph networks use neighborhood aggregation; on graphs under 100 nodes, accuracy is preserved, but larger graphs are not evaluated."},
        {"source_id": "p2.md", "paragraph_id": "p0001", "location": "p2.md:p0001", "page": 1, "section": "",
         "text": "C. Author. Attention for Graphs. ICLR 2025."},
        {"source_id": "p2.md", "paragraph_id": "p0002", "location": "p2.md:p0002", "page": 1, "section": "",
         "text": "Graph transformers use global attention; experiments on graphs under 100 nodes show stable accuracy, but larger graphs are not evaluated."},
        {"source_id": "own.md", "paragraph_id": "p0001", "location": "own.md:p0001", "page": 1, "section": "Results",
         "text": "Section 3 describes our evaluation. Table 2 reports condition X on 1,000-node graphs; no other conditions are tested."},
    ]
    def work(wid: str, title: str, authors: str, year: str, venue: str, source: str,
             route: str, method: str) -> dict:
        metadata = "%s. %s. %s %s." % (authors, title, venue, year)
        quote = ("Graph networks use neighborhood aggregation; on graphs under 100 nodes, accuracy is preserved, but larger graphs are not evaluated."
                 if wid == "W1" else
                 "Graph transformers use global attention; experiments on graphs under 100 nodes show stable accuracy, but larger graphs are not evaluated.")
        return {"work_id": wid, "title": title, "authors": authors, "year": year, "venue_source": venue,
                "doi_or_url": "not supplied", "route": route, "problem": "graph scaling", "method": method,
                "data_or_setting": "graphs under 100 nodes", "conclusion": "accuracy is stable at the evaluated scale",
                "limitation": "larger graphs are not evaluated", "source_id": source,
                "paragraph_id": "p0002", "location": source + ":p0002", "quote": quote,
                "metadata_paragraph_id": "p0001", "metadata_quote": metadata,
                "conclusion_paragraph_id": "p0002", "conclusion_quote": quote,
                "limitation_paragraph_id": "p0002", "limitation_quote": quote, "status": "reported"}
    works = [work("W1", "Message Passing at Scale", "A. Author and B. Author", "2024", "NeurIPS", "p1.md",
                  "message passing", "neighborhood aggregation"),
             work("W2", "Attention for Graphs", "C. Author", "2025", "ICLR", "p2.md",
                  "attention", "global attention")]
    matrix = {"grouping_basis": "method route under the same evaluated graph scale", "citation_style": "numeric",
              "groups": [
                  {"group_id": "G1", "label": "message passing", "work_ids": ["W1"],
                   "comparison": "neighborhood aggregation at small scale", "tradeoff": "local aggregation; no large-graph evaluation"},
                  {"group_id": "G2", "label": "attention", "work_ids": ["W2"],
                   "comparison": "global attention at small scale", "tradeoff": "global interactions; no large-graph evaluation"}],
              "works": works,
              "coverage": {"corpus_scope": "both supplied related papers and the own manuscript",
                           "key_work_ids": ["W1", "W2"], "recent_work_ids": ["W2"], "excluded": []}}
    supports = [{"work_id": w["work_id"], "paragraph_id": "p0002", "limitation_quote": w["limitation_quote"]} for w in works]
    gap_map = {"gap_chain": [{"gap_id": "R1", "gap_type": "shared_limitation",
                              "observed_limitation": "both routes omit evaluation on larger graphs",
                              "supported_by": supports,
                              "inference_rationale": "the same missing evaluation condition holds for both method routes",
                              "inferred_gap": "graph-learning evaluation beyond 100 nodes remains uncovered in the supplied studies",
                              "addressed_by": "C1", "scope_limit": "only the two supplied studies", "status": "inferred"}],
               "contributions": [{"contribution_id": "C1", "claim": "we evaluate condition X on 1,000-node graphs",
                                  "evidence_location": "Table 2", "source_id": "own.md", "paragraph_id": "p0001",
                                  "location": "own.md:p0001",
                                  "quote": "Section 3 describes our evaluation. Table 2 reports condition X on 1,000-node graphs; no other conditions are tested.",
                                  "scope_limit": "only condition X", "result_type": "experiment", "status": "reported"}]}
    sentences_by_role = {
        "background": "Message-passing graph models have not been evaluated beyond 100-node graphs, leaving their scaling behavior unresolved. [W1][E1]",
        "related_work": "Message passing preserves accuracy on graphs under 100 nodes but omits larger graphs. [W1][E2]\nGlobal attention shows stable accuracy at the same small scale and also omits larger graphs. [W2][E3]",
        "gap": "Taken together, these two studies support the author inference that graph-learning evaluation beyond 100 nodes remains uncovered. [W1][W2][R1][E4]",
        "contribution": "We evaluate condition X on 1,000-node graphs in Table 2; this result is limited to condition X. [C1][E5]",
    }
    draft = "\n\n".join(["## 研究背景 Background", sentences_by_role["background"], "## 相关工作 Related Work",
                         sentences_by_role["related_work"], "## 研究空白 Research Gap", sentences_by_role["gap"],
                         "## 本文贡献 Contributions", sentences_by_role["contribution"]]) + "\n"
    def anchor(aid: str, role: str, claim: str, source: str, pid: str, quote: str) -> dict:
        return {"anchor_id": aid, "claim_id": "CL" + aid[1:], "section": role, "claim": claim,
                "draft_sentence": (sentences_by_role[role].split("\n")[0 if aid == "E2" else 1]
                                   if role == "related_work" else sentences_by_role[role]),
                "source_id": source, "paragraph_id": pid, "location": source + ":" + pid,
                "quote": quote, "status": "reported"}
    evidence = {"source_roles": {"p1.md": "related_work", "p2.md": "related_work", "own.md": "own_work"},
                "section_headings": {"background": "研究背景 Background", "related_work": "相关工作 Related Work",
                                     "gap": "研究空白 Research Gap", "contribution": "本文贡献 Contributions"},
                "uncertainties": [],
                "anchors": [
                    anchor("E1", "background", "message-passing models are not evaluated beyond 100 nodes", "p1.md", "p0002", works[0]["quote"]),
                    anchor("E2", "related_work", "message passing omits larger graphs", "p1.md", "p0002", works[0]["quote"]),
                    anchor("E3", "related_work", "global attention omits larger graphs", "p2.md", "p0002", works[1]["quote"]),
                    anchor("E4", "gap", "both studies omit evaluation beyond 100 nodes", "p1.md", "p0002", works[0]["quote"]),
                    anchor("E5", "contribution", "our evaluation covers 1,000-node graphs", "own.md", "p0001", gap_map["contributions"][0]["quote"]),
                ]}
    return {"blocks": blocks, "matrix": matrix, "gap_map": gap_map, "evidence": evidence, "draft": draft}


def selftest() -> dict:
    bundle = synthetic_bundle()
    good = postwrite(bundle["matrix"], bundle["gap_map"], bundle["evidence"], bundle["draft"], bundle["blocks"])
    assert good["passed"], json.dumps(good["blocking"], ensure_ascii=False, indent=2)
    outcomes: dict[str, str] = {"positive": "passed"}

    def blocked(name: str, code: str, mutate) -> None:
        b = copy.deepcopy(bundle)
        mutate(b)
        report = postwrite(b["matrix"], b["gap_map"], b["evidence"], b["draft"], b["blocks"])
        assert not report["passed"], name + " unexpectedly passed"
        assert any(x["code"] == code for x in report["blocking"]), (name, code, report["blocking"])
        outcomes[name] = code

    blocked("cross_source_quote", "claim_not_supported",
            lambda b: b["evidence"]["anchors"][0].update(source_id="p2.md", location="p2.md:p0002"))
    blocked("wrong_paragraph", "claim_not_supported",
            lambda b: b["matrix"]["works"][0].update(limitation_paragraph_id="p0001"))
    blocked("empty_corpus", "missing_corpus", lambda b: b.update(blocks=[]))
    blocked("unverified_cannot_succeed", "unresolved_status",
            lambda b: b["evidence"]["anchors"][0].update(status="unverified", uncertainty_id="U1"))
    blocked("duplicate_gap_support", "gap_not_derived",
            lambda b: b["gap_map"]["gap_chain"][0].update(supported_by=[b["gap_map"]["gap_chain"][0]["supported_by"][0]] * 2))
    blocked("malformed_anchor", "incomplete_schema", lambda b: b["evidence"].update(anchors=["bad"] + b["evidence"]["anchors"]))
    blocked("headings_without_prose", "missing_section", lambda b: b.update(draft="## Background\n## Related Work\n## Research Gap\n## Contributions\n"))
    blocked("wrong_metadata_year", "metadata_mismatch", lambda b: b["matrix"]["works"][0].update(year="1899"))
    blocked("foreign_contribution_source", "contribution_unbacked",
            lambda b: b["gap_map"]["contributions"][0].update(source_id="p1.md", paragraph_id="p0002", location="p1.md:p0002",
                                                               quote=b["matrix"]["works"][0]["quote"], evidence_location="p1.md:p0002"))
    blocked("numeric_fidelity", "numeric_mismatch", lambda b: b["gap_map"]["contributions"][0].update(claim="we evaluate 2,000-node graphs"))
    blocked("missing_gap_rationale", "incomplete_schema",
            lambda b: b["gap_map"]["gap_chain"][0].update(inference_rationale=""))
    blocked("unknown_contribution_link", "gap_not_derived", lambda b: b["gap_map"]["gap_chain"][0].update(addressed_by="C999"))
    blocked("duplicate_work_id", "duplicate_id", lambda b: b["matrix"]["works"][1].update(work_id="W1"))
    blocked("missing_recent_coverage", "incomplete_coverage", lambda b: b["matrix"]["coverage"].update(recent_work_ids=[]))
    blocked("unanchored_assertion", "anchorless", lambda b: b.update(draft=b["draft"] + "\nThis broad assertion has no supporting evidence and adds an unsupported conclusion.\n"))
    blocked("work_marker_is_not_evidence", "anchorless",
            lambda b: b.update(draft=b["draft"] + "\nGlobal attention reaches 9,999 percent accuracy in this unsupported statement. [W2]\n"))
    blocked("standalone_unresolved_record", "unresolved_status",
            lambda b: b["evidence"]["uncertainties"].append({"uncertainty_id": "U9", "reason": "metadata remains unverified"}))
    blocked("scalar_metadata_type", "incomplete_schema", lambda b: b["matrix"]["works"][0].update(authors=["Fabricated Author"]))
    blocked("partial_title", "metadata_mismatch", lambda b: b["matrix"]["works"][0].update(title="Message"))
    blocked("invented_doi", "metadata_mismatch", lambda b: b["matrix"]["works"][0].update(doi_or_url="10.9999/not-in-source"))
    blocked("cross_namespace_id", "incomplete_schema", lambda b: b["matrix"]["works"][0].update(work_id="E1"))

    def duplicate_paper(b):
        duplicate = copy.deepcopy(b["matrix"]["works"][0])
        duplicate["work_id"] = "W2"
        b["matrix"]["works"][1] = duplicate
        b["gap_map"]["gap_chain"][0]["supported_by"][1] = {
            "work_id": "W2", "paragraph_id": duplicate["limitation_paragraph_id"],
            "limitation_quote": duplicate["limitation_quote"]}
    blocked("duplicate_paper_identity", "duplicate_paper", duplicate_paper)

    def orphan_contribution(b):
        orphan = copy.deepcopy(b["gap_map"]["contributions"][0])
        orphan["contribution_id"] = "C2"
        b["gap_map"]["contributions"].append(orphan)
        old = "We evaluate condition X on 1,000-node graphs in Table 2; this result is limited to condition X. [C1][E5]"
        new = "We evaluate condition X on 1,000-node graphs in Table 2; this result is limited to condition X. [C1][C2][E5]"
        b["draft"] = b["draft"].replace(old, new)
        b["evidence"]["anchors"][4]["draft_sentence"] = new
    blocked("orphan_contribution", "contribution_unbacked", orphan_contribution)

    def changed_rendered_number(b):
        old = "We evaluate condition X on 1,000-node graphs in Table 2; this result is limited to condition X. [C1][E5]"
        new = "We evaluate condition X on 9,999-node graphs in Table 2; this result is limited to condition X. [C1][E5]"
        b["draft"] = b["draft"].replace(old, new)
        b["evidence"]["anchors"][4]["draft_sentence"] = new
    blocked("changed_rendered_number", "numeric_mismatch", changed_rendered_number)

    def scientific_notation_number(b):
        old = "We evaluate condition X on 1,000-node graphs in Table 2; this result is limited to condition X. [C1][E5]"
        new = "We evaluate condition X on 1,000e9-node graphs in Table 2; this result is limited to condition X. [C1][E5]"
        b["draft"] = b["draft"].replace(old, new)
        b["evidence"]["anchors"][4]["draft_sentence"] = new
    blocked("scientific_notation_number", "numeric_mismatch", scientific_notation_number)
    blocked("malformed_uncertainty_container", "incomplete_schema",
            lambda b: b["evidence"].update(uncertainties={"uncertainty_id": "U9", "reason": "unresolved"}))

    def doi_prefix(b):
        work = b["matrix"]["works"][0]
        work["metadata_quote"] += " DOI: 10.1234/foobar"
        b["blocks"][0]["text"] += " DOI: 10.1234/foobar"
        work["doi_or_url"] = "10.1234/foo"
    blocked("doi_prefix", "metadata_mismatch", doi_prefix)

    def cross_source_clone(b):
        duplicate = copy.deepcopy(b["matrix"]["works"][0])
        duplicate["work_id"] = "W2"
        duplicate["source_id"] = "p3.md"
        duplicate["location"] = "p3.md:p0002"
        b["matrix"]["works"][1] = duplicate
        for block in copy.deepcopy(b["blocks"][:2]):
            block["source_id"] = "p3.md"
            block["location"] = block["location"].replace("p1.md", "p3.md")
            b["blocks"].append(block)
        b["gap_map"]["gap_chain"][0]["supported_by"][1] = {
            "work_id": "W2", "paragraph_id": duplicate["limitation_paragraph_id"],
            "limitation_quote": duplicate["limitation_quote"]}
    blocked("cross_source_clone", "duplicate_paper", cross_source_clone)

    # Custom headings make the section parser language-independent without translating evidence.
    localized = copy.deepcopy(bundle)
    labels = {"background": "Antecedentes", "related_work": "Trabajo relacionado", "gap": "Laguna de investigación", "contribution": "Contribuciones"}
    localized["evidence"]["section_headings"] = labels
    for old, new in [("研究背景 Background", labels["background"]), ("相关工作 Related Work", labels["related_work"]),
                     ("研究空白 Research Gap", labels["gap"]), ("本文贡献 Contributions", labels["contribution"])]:
        localized["draft"] = localized["draft"].replace(old, new)
    localized_report = postwrite(localized["matrix"], localized["gap_map"], localized["evidence"], localized["draft"], localized["blocks"])
    assert localized_report["passed"], localized_report["blocking"]
    outcomes["custom_language_headings"] = "passed"
    return {"selftest": "passed", "synthetic_only": True, "schema_version": VERSION,
            "positive_checks": len(good["checks"]), "cases": outcomes,
            "negative_blocking_codes": sorted({x["code"] for x in good["blocking"]}) if not good["passed"] else sorted({
                "claim_not_supported", "evidence_locator_mismatch", "missing_corpus", "unresolved_status",
                "gap_not_derived", "incomplete_schema", "missing_section", "metadata_mismatch",
                "contribution_unbacked", "numeric_mismatch", "duplicate_id", "duplicate_paper", "incomplete_coverage", "anchorless"})}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="command")
    p = sub.add_parser("prewrite")
    p.add_argument("--matrix", required=True); p.add_argument("--blocks", required=True); p.add_argument("--report")
    p = sub.add_parser("postwrite")
    p.add_argument("--matrix", required=True); p.add_argument("--gap-map", required=True); p.add_argument("--evidence", required=True)
    p.add_argument("--draft", required=True); p.add_argument("--blocks", required=True); p.add_argument("--report")
    sub.add_parser("selftest")
    args = ap.parse_args()
    try:
        if args.command == "selftest" or args.selftest or not args.command:
            result: Any = selftest()
            exit_code = 0
        else:
            matrix, e1 = read_json(args.matrix, {})
            blocks, e2 = read_json(args.blocks, [])
            if args.command == "prewrite":
                result = prewrite(matrix, blocks)
                errors = [e1, e2]
            else:
                gap_map, e3 = read_json(args.gap_map, {})
                evidence, e4 = read_json(args.evidence, {})
                draft, e5 = read_text(args.draft)
                result = postwrite(matrix, gap_map, evidence, draft, blocks)
                errors = [e1, e2, e3, e4, e5]
            for error in errors:
                if error:
                    result["blocking"].append({"code": "input_read_error", "check": "cli_input", "detail": error})
            result["passed"] = not result["blocking"]
            result["success_eligible"] = result["passed"]
            exit_code = 0 if result["passed"] else 2
        if getattr(args, "report", None):
            rp = Path(args.report)
            rp.parent.mkdir(parents=True, exist_ok=True)
            rp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return exit_code
    except Exception as exc:
        print(json.dumps({"stage": args.command or "selftest", "passed": False, "success_eligible": False,
                          "blocking": [{"code": "runtime_error", "check": "specialist",
                                        "detail": "%s: %s" % (type(exc).__name__, exc)}],
                          "warnings": [], "checks": [], "coverage": {}}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
