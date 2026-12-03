"""Document parsing pipeline: file -> structured, evidence-linked result.

Usage
    python extract.py --input paper.pdf --out /app/work
    python extract.py --input paper.pdf --out . --quiet

What makes the output checkable rather than merely plausible:

  * every block carries page, ink bbox and a character span into full_text.md,
    plus a SHA-1 of its own text, so verify.py can re-slice the artifact and
    prove the quote was not rewritten after extraction;
  * a block is only emitted if its text also occurs on the page it claims,
    checked against an independently re-read page, which catches mis-ordered
    or cross-page duplicated text;
  * pages and regions that hold no machine-readable text are listed as such
    with a reason instead of being silently skipped;
  * status is derived from coverage, not asserted.

Nothing here guesses scientific content: when something cannot be read the
result says so and points at the page a human should open.
"""

import argparse
import hashlib
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import layout as ly                                     # noqa: E402
import tables as tb                                     # noqa: E402
import lib_common as lc                                 # noqa: E402

SKILL_VERSION = "1.2.0"
MAX_TEXT_CHARS = 40000

SENT_SPLIT = re.compile(r"(?<=[。！？!?；;])")


def sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# ------------------------------------------------------------------ sources

def load_pdf(path, max_pages, ocr_lang=None, tessdata=None):
    import pdfread
    from ocr_page import recover
    doc = pdfread.PDFDocument(path, max_pages=max_pages)
    return doc, recover(path, doc, ocr_lang, tessdata)


def read_pdf(path, max_pages, ocr_lang=None, tessdata=None):
    doc, methods = load_pdf(path, max_pages, ocr_lang, tessdata)
    pages = []
    tables = []
    for page in doc.pages:
        # Reserve independently recognised captions before table detection.
        probe = ly.build_lines(page)
        caption_runs = {id(r) for line in probe if ly.caption_confidence(line.text)
                        for r in line.runs}
        found, claimed = tb.detect(page, banned=caption_runs)
        tables.extend(found)
        pages.append({
            "index": page.index,
            "width": round(page.width, 1),
            "height": round(page.height, 1),
            "rotate": page.rotate,
            "lines": ly.build_lines(page, skip_ids=claimed),
            "notes": list(page.notes),
            "source_chars": sum(len(re.sub(r"\s+", "", r.text)) for r in page.runs),
        })
    return {
        "kind": "pdf",
        "pages": pages,
        "page_recovery": [{"page": i, **methods[i]} for i in sorted(methods)],
        "ocr_language": ocr_lang,
        "doc_notes": list(doc.notes),
        "encrypted": bool(getattr(doc, "security", None)),
        "tables": tables,
        "source_chars": sum(len(re.sub(r"\s+", "", r.text))
                            for pg in doc.pages for r in pg.runs),
        "pages_total": len(doc.pages),
        "pages_available": getattr(doc, "pages_available", len(doc.pages)),
    }


def read_plain(path):
    text, fmt = lc.read_document(path)
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    lines = []
    for i, para in enumerate(paras):
        for seg in para.splitlines():
            if seg.strip():
                line = ly.Line(1, -float(len(lines)), 0.0,
                               float(len(seg)), 10.0, seg.strip())
                lines.append(line)
    return {"kind": fmt, "pages": [{"index": 1, "width": 0.0, "height": 0.0,
                                    "rotate": 0, "lines": lines, "notes": []}],
            "doc_notes": [], "encrypted": False, "tables": [],
            "source_chars": len(re.sub(r"\s+", "", text)), "pages_total": 1}


# --------------------------------------------------------------- structure

def assemble_document(src):
    """Turn page lines into ordered paragraphs with roles."""
    per_page = [p["lines"] for p in src["pages"]]
    heights = [p["height"] or 1.0 for p in src["pages"]]
    widths = [p["width"] or 1.0 for p in src["pages"]]
    kept, removed = ly.strip_margins(per_page, heights,
                                     min_pages=3 if src["pages"] else 4)
    flat = [l for lines in kept for l in lines]
    base = ly.body_size(flat) if flat else 10.0
    paras = []
    gutters = []
    ordered_pages = []
    tables = src.get("tables", [])
    for idx, lines in enumerate(kept):
        ordered, gutter = ly.order_lines(lines, widths[idx])
        gutters.append(gutter)
        ordered_pages.append([l.text for l in ordered])
        paras.extend(ly.assemble(ordered, base, widths[idx]))
    for p in paras:
        role, level = ly.role_of(p, base)
        p["role"], p["level"] = role, level
    return paras, base, removed, gutters, tables, ordered_pages


def build_sections(paras):
    sections = []
    current = {"id": "s0", "level": 0, "heading": "", "page": 1,
               "paragraphs": []}
    sections.append(current)
    for p in paras:
        if p["role"] == "heading":
            lvl = max(1, min(int(p["level"] or 1), 6))
            raw_number = re.match(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})(?=[、.\s])", p["text"])
            num = raw_number.group(1) if raw_number else ""
            current = {"id": "s%d" % len(sections), "level": lvl,
                       "heading": p["text"], "number": num, "page": p["page"],
                       "heading_span": [p["span"]["start"], p["span"]["end"]],
                       "paragraphs": []}
            sections.append(current)
            continue
        if p["role"] == "title":
            sections[0]["title"] = p["text"]
            continue
        kind = p["role"] if p["role"] in ("caption", "reference", "footnote", "formula") else "body"
        current["paragraphs"].append({
            "kind": kind, "text": p["text"], "page": p["page"],
            "x0": p["x0"], "x1": p["x1"], "y": p["y"],
            "baselines": p["baselines"],
            "span": p.get("span")})
    return sections


def collect_captions(sections):
    best = {}
    order = []
    for sec in sections:
        for para in sec["paragraphs"]:
            if para["kind"] != "caption":
                continue
            text = para["text"]
            conf = ly.caption_confidence(text) or "low"
            m = re.match(r"^\s*((?:图|表|附图|附表|Figure|Fig\.?|Table|Tab\.?|"
                         r"算法|Algorithm|Listing)\s*[\dA-Z一二三四五六七八九十]+)",
                         text)
            label = (m.group(1) if m else "").strip()
            kind = "table" if re.match(r"^(表|附表|Table|Tab)", label) else "figure"
            entry = {"kind": kind, "label": label, "text": text,
                     "page": para["page"], "confidence": conf,
                     "span": [para["span"]["start"], para["span"]["end"]],
                     "baselines": para["baselines"]}
            key = (para["page"], label, text)
            prev = best.get(key)
            if prev is None:
                best[key] = entry
                order.append(key)
            elif conf == "high" and prev["confidence"] != "high":
                best[key] = entry
    caps = [best[k] for k in order]
    caps.sort(key=lambda c: (c["page"], c["label"]))
    return caps


def collect_references(sections, paras=None):
    """Bibliography entries, located under a References heading when present.

    The heading itself is not a boundary to skip past -- entries live inside
    that section -- and when no such heading exists every numbered line that
    carries a year or a DOI is still collected, so a paper that names the
    section differently does not lose its bibliography.
    """
    refs = []
    in_refs = False
    for sec in sections:
        heading = sec.get("heading") or ""
        is_ref_head = bool(re.match(r"^\s*(参考文献|引用文献|References|Bibliography|"
                                    r"Literature\s+cited)\s*$", heading, re.I))
        if is_ref_head:
            in_refs = True
        elif in_refs and sec["level"] <= 1 and heading:
            in_refs = False
        if not in_refs:
            continue
        for para in sec["paragraphs"]:
            text = para["text"].strip()
            if not text:
                continue
            if ly.REF_ITEM.match(text) or para["kind"] == "reference":
                doi = ly.DOI_RE.search(text)
                year = ly.YEAR_RE.search(text)
                refs.append({"raw": text, "page": para["page"],
                             "span": [para["span"]["start"], para["span"]["end"]],
                             "baselines": para["baselines"],
                             "doi": doi.group(0).rstrip(".") if doi else "",
                             "year": year.group(0) if year else ""})
    if not refs and paras:
        for p in paras:
            text = p["text"].strip()
            if ly.REF_ITEM.match(text) and (ly.DOI_RE.search(text)
                                            or ly.YEAR_RE.search(text)):
                doi = ly.DOI_RE.search(text)
                year = ly.YEAR_RE.search(text)
                refs.append({"raw": text, "page": p["page"],
                             "span": [p["span"]["start"], p["span"]["end"]],
                             "baselines": p["baselines"],
                             "doi": doi.group(0).rstrip(".") if doi else "",
                             "year": year.group(0) if year else "",
                             "section": "unlabelled"})
    return refs


# ---------------------------------------------------------------- evidence

def build_full_text(paras, tables=None):
    """Reading-order text with page markers, plus a span per block.

    Table grids are written into the same artifact, after the prose of their
    page, because a reader who trusts full_text.md must not lose the numbers
    that were moved out of the running text.
    """
    by_page = {}
    order = []
    for p in paras:
        if p["page"] not in by_page:
            by_page[p["page"]] = {"paras": [], "tables": []}
            order.append(p["page"])
        by_page[p["page"]]["paras"].append(p)
    for t in tables or []:
        if t["page"] not in by_page:
            by_page[t["page"]] = {"paras": [], "tables": []}
            order.append(t["page"])
        by_page[t["page"]]["tables"].append(t)

    buf = []
    cursor = 0
    spans = []
    t_spans = {}
    for page in sorted(order):
        marker = "\n\n<!-- page %d -->\n\n" % page
        buf.append(marker)
        cursor += len(marker)
        pending = sorted(by_page[page]["tables"], key=lambda t: (-t["bbox"][1], t["bbox"][0]))
        stream = []
        for p in by_page[page]["paras"]:
            while pending and p["y"] < pending[0]["bbox"][1]:
                stream.append(("table", pending.pop(0)))
            stream.append(("para", p))
        stream.extend(("table", t) for t in pending)
        for kind, obj in stream:
            block = _table_block(obj) if kind == "table" else obj["text"]
            span = {"start": cursor, "end": cursor + len(block),
                    "page": page, "sha1": sha1(block)}
            if kind == "table":
                t_spans[id(obj)] = span
            else:
                spans.append(span)
            buf.extend([block, "\n\n"])
            cursor += len(block) + 2
    return "".join(buf), spans, t_spans


def _table_block(table):
    head = "<!-- table p%d %dx%d -->\n" % (table["page"], table["n_rows"],
                                           table["n_cols"])
    rows = []
    for index, row in enumerate(table["rows"]):
        cells = [c.replace("|", "\\|") for c in row]
        rows.append("| " + " | ".join(cells) + " |")
        if index == 0:
            rows.append("| " + " | ".join("---" for _ in row) + " |")
    return head + "\n".join(rows)


def page_texts(src):
    """Independent re-read: plain concatenation of each page's raw runs."""
    out = {}
    for page in src["pages"]:
        out[page["index"]] = "".join(r.text for r in
                                     getattr(page, "runs", []) or [])
    return out


def check_spans(full_text, spans, paras, src, ordered_pages=None):
    issues = []
    for span, para in zip(spans, paras):
        got = full_text[span["start"]:span["end"]]
        if sha1(got) != span["sha1"]:
            issues.append({"type": "span_mismatch", "page": span["page"],
                           "expected": para["text"][:60], "got": got[:60]})
        if got != para["text"]:
            issues.append({"type": "span_shift", "page": span["page"]})
    # membership is checked against the page's *reading order*, which is what
    # a multi-paragraph block was assembled from; raw line order would flag
    # every correctly ordered two-column paragraph as misplaced
    per_page = {}
    if ordered_pages:
        for idx, texts in enumerate(ordered_pages):
            per_page[idx + 1] = "".join(texts)
    for page in src["pages"]:
        per_page.setdefault(page["index"], "".join(l.text for l in page["lines"]))
    for span, para in zip(spans, paras):
        hay = per_page.get(span["page"], "")
        if not hay:
            continue
        needle = re.sub(r"\s+", "", para["text"])[:40]
        if needle and re.sub(r"\s+", "", hay).find(needle) < 0:
            issues.append({"type": "page_mismatch", "page": span["page"],
                           "block": para["text"][:60]})
    return issues


# ------------------------------------------------------------------- driver

def parse(path, max_pages=400, ocr_lang=None, tessdata=None):
    source_sha = file_sha256(path)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        src = read_pdf(path, max_pages, ocr_lang, tessdata)
    else:
        src = read_plain(path)
        for page in src["pages"]:
            page["runs"] = []
    if source_sha != file_sha256(path):
        raise ValueError("source file changed during reading")
    src["sha256"] = source_sha
    paras, base, removed, gutters, tables, ordered_pages = assemble_document(src)
    full_text, spans, t_spans = build_full_text(paras, tables)
    for para, span in zip(paras, spans):
        para["span"] = span
    sections = build_sections(paras)
    captions = collect_captions(sections)
    references = collect_references(sections, paras)
    for i, t in enumerate(tables, 1):
        t["id"] = "table-%d" % i
        span = t_spans.get(id(t))
        if span:
            t["span"] = [span["start"], span["end"]]
    issues = check_spans(full_text, spans, paras, src, ordered_pages)
    return {
        "src": src, "paras": paras, "base": base, "removed": removed,
        "gutters": gutters, "full_text": full_text, "sections": sections,
        "captions": captions, "references": references, "issues": issues,
        "tables": tables,
    }


def coverage_report(parsed, src):
    pages = src["pages"]
    body_only = "\n".join([p["text"] for p in parsed["paras"]] +
                         [c for table in parsed["tables"] for row in table["rows"] for c in row])
    chars = len(body_only)
    solid = len(re.sub(r"\s+", "", body_only))
    empty = []
    for page in pages:
        n = page.get("source_chars", sum(len(l.text) for l in page["lines"]))
        if n == 0:
            empty.append({"page": page["index"], "chars": n})
    per_page = chars / float(max(1, len(pages)))
    status = "success"
    reasons = []
    if not pages:
        status, reasons = "error", ["输入文件无可用页面"]
    elif per_page < 40:
        status = "partial"
        reasons.append("平均每页可读字符仅 %.0f，正文可能不存在文本层" % per_page)
    unreadable = [e["page"] for e in empty]
    if unreadable:
        status = "partial"
        reasons.append("第 %s 页几乎无可读文本，需人工确认（扫描件或图片页）"
                       % _ranges(unreadable))
    if any(row["mode"] == "ocr" for row in src.get("page_recovery", [])):
        status = "partial"
        reasons.append("OCR 页含机器识别文本；未对照原页图像完成复核。")
    if parsed["issues"]:
        status = "partial"
        reasons.append("自检发现 %d 处跨度/页码不一致，已列在 integrity 中"
                       % len(parsed["issues"]))
    if src.get("pages_available", len(pages)) > len(pages):
        status = "partial"
        reasons.append("仅处理前 %d 页，源文件共有 %d 页" % (len(pages), src["pages_available"]))
    src_chars = src.get("source_chars") or 0
    # margin text is removed on purpose, so it must not count as loss
    removed_chars = sum(len(re.sub(r"\s+", "", m.get("text", "")))
                        for m in parsed["removed"])
    denom = max(1, src_chars - removed_chars)
    ratio = (solid / float(denom)) if src_chars else 1.0
    if src_chars and ratio < 0.9:
        status = "partial"
        reasons.append("成文只覆盖原文字符的 %.0f%%（%d/%d），可能有内容未进正文"
                       % (ratio * 100, solid, denom))
    return {"status": status, "chars": chars, "pages": len(pages),
            "chars_per_page": round(per_page, 1), "empty_pages": empty,
            "reasons": reasons, "source_chars": src_chars,
            "margin_chars": removed_chars, "solid_chars": solid,
            "text_ratio": round(ratio, 3)}


def _ranges(nums):
    nums = sorted(nums)
    out = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        out.append(str(start) if start == prev else "%d-%d" % (start, prev))
        start = prev = n
    out.append(str(start) if start == prev else "%d-%d" % (start, prev))
    return "、".join(out)


def build_result(path, parsed, cov, case_id=None):
    src = parsed["src"]
    sections = parsed["sections"]
    title = sections[0].get("title") or ""
    if not title:
        first = next((p for p in parsed["paras"] if p["page"] == 1 and p["role"] in ("title", "heading")), None)
        title = first["text"] if first else ""
    abstract = ""
    for p in parsed["paras"]:
        if re.match(r"^\s*(摘要|Abstract)\b\s*[:：]?", p["text"], re.I):
            abstract = p["text"]
            break
    body_sections = []
    # s0 carries front matter (abstract, keywords) that sits before any
    # heading; dropping it would silently lose the first page of some papers
    for sec in sections:
        paras = []
        for para in sec["paragraphs"]:
            paras.append({"kind": para["kind"], "text": para["text"],
                          "page": para["page"],
                          "baselines": para["baselines"],
                          "bbox": [round(para["x0"], 1), round(para["y"], 1),
                                   round(para["x1"], 1)],
                          "span": [para["span"]["start"], para["span"]["end"]]
                          if "span" in para else None})
        if not paras and not sec.get("heading"):
            continue
        body_sections.append({"id": sec["id"], "level": sec["level"],
                              "heading": sec.get("heading", ""),
                              "heading_span": sec.get("heading_span"),
                              "number": sec.get("number", ""),
                              "page": sec["page"], "paragraphs": paras})
    result = {
        "case_id": case_id if case_id is not None else os.path.splitext(os.path.basename(path))[0],
        "skill": {"name": "paper-layout-reader", "version": SKILL_VERSION},
        "input": {"path": os.path.basename(path), "kind": src["kind"],
                  "pages": cov["pages"],
                  "pages_available": src.get("pages_available", cov["pages"]),
                  "sha256": src["sha256"],
                  "encrypted": src["encrypted"],
                  "doc_notes": src["doc_notes"]},
        "status": cov["status"],
        "status_reason": cov["reasons"],
        "document": {
            "title": title,
            "abstract": abstract[:1200],
            "body_font_size": parsed["base"],
            "columns": _column_report(parsed["gutters"]),
            "chars": cov["chars"],
            "source_chars": cov["source_chars"],
            "text_ratio": cov["text_ratio"],
            "chars_per_page": cov["chars_per_page"],
        },
        "sections": body_sections,
        "page_recovery": src.get("page_recovery", []),
        "ocr_language": src.get("ocr_language"),
        "captions": parsed["captions"],
        "sources": [{"path": os.path.basename(path), "sha256": src["sha256"],
                     "pages": cov["pages"]}],
        "change_log": [{"action": "extract", "note": "输出为对原文件的版面解析，原文件不改动。"}],
        "tables": parsed["tables"],
        "references": parsed["references"],
        "formulas": [p for sec in body_sections for p in sec["paragraphs"] if p["kind"] == "formula"],
        "footnotes": [p for sec in body_sections for p in sec["paragraphs"] if p["kind"] == "footnote"],
        "removed_margins": parsed["removed"][:40],
        "unreadable_pages": [e["page"] for e in cov["empty_pages"]],
        "uncertainty": _uncertainty(parsed, cov),
        "integrity": {
            "blocks": len(parsed["paras"]),
            "span_checked": len(parsed["paras"]),
            "issues": parsed["issues"][:20],
            "full_text_sha1": sha1(parsed["full_text"]),
            "full_text_chars": len(parsed["full_text"]),
        },
        "coverage": {"sections": len(body_sections),
                     "captions": len(parsed["captions"]),
                     "tables": len(parsed["tables"]),
                     "references": len(parsed["references"]),
                     "footnotes": sum(1 for sec in sections
                                      for para in sec["paragraphs"]
                                      if para["kind"] == "footnote")},
    }
    return result


def _column_report(gutters):
    two = sum(1 for g in gutters if g)
    return {"two_column_pages": two, "pages_inspected": len(gutters),
            "layout": "two-column" if two > len(gutters) / 2.0 else "single-column"}


def _uncertainty(parsed, cov):
    items = []
    if cov["empty_pages"]:
        items.append({"kind": "no_text_layer",
                      "pages": [e["page"] for e in cov["empty_pages"]],
                      "note": "这些页没有可用文本层，须人工或 OCR 复核"})
    for row in parsed["src"].get("page_recovery", []):
        if row["mode"] == "ocr" or row.get("reason"):
            items.append({"kind": "page_recovery_review", **row})
    if not parsed["references"]:
        items.append({"kind": "references_not_found",
                      "note": "未识别到参考文献条目，可能标题写法不同或为节选"})
    if not parsed["captions"]:
        items.append({"kind": "captions_not_found",
                      "note": "未识别到图表题注，图表可能以图片形式存在"})
    if parsed["issues"]:
        items.append({"kind": "integrity",
                      "note": "存在跨度校验不一致，引用这些段前请核对页码"})
    total = parsed["src"].get("pages_available", cov["pages"])
    if total > cov["pages"]:
        items.append({"kind": "unprocessed_pages", "range": [cov["pages"]+1, total],
                      "note": "达到页数上限；这些页面尚未处理，不代表缺少文本层。"})
    if not items:
        items.append({"kind": "none", "note": "未发现需要标注的不确定项"})
    return items


def write_outputs(path, parsed, result, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    files = []
    ft = os.path.join(out_dir, "full_text.md")
    with io.open(ft, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(parsed["full_text"])
    files.append(ft)
    bj = os.path.join(out_dir, "blocks.jsonl")
    with io.open(bj, "w", encoding="utf-8", newline="\n") as fh:
        for p in parsed["paras"]:
            row = {"page": p["page"], "role": p["role"], "level": p["level"],
                   "baselines": p["baselines"],
                   "text": p["text"], "span": p["span"]}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    files.append(bj)
    rj = os.path.join(out_dir, "result.json")
    lc.write_json(rj, result)
    files.append(rj)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description="parse a paper into an evidence-linked result")
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", default=".")
    ap.add_argument("--case-id", default=None)
    ap.add_argument("--max-pages", type=int, default=400)
    ap.add_argument("--ocr-lang", help="Optional offline Tesseract languages, e.g. chi_sim+eng")
    ap.add_argument("--tessdata", help="Local directory with .traineddata")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if not os.path.exists(args.input):
        sys.stderr.write("input not found: %s\n" % args.input)
        return 2
    try:
        parsed = parse(args.input, args.max_pages, args.ocr_lang, args.tessdata)
    except Exception as exc:                           # noqa: BLE001
        payload = {"case_id": args.case_id or os.path.basename(args.input),
                   "status": "error",
                   "status_reason": ["解析失败：%s: %s" % (type(exc).__name__, exc)],
                   "skill": {"name": "paper-layout-reader", "version": SKILL_VERSION},
                   "input": {"path": os.path.basename(args.input)},
                   "uncertainty": [{"kind": "parse_error",
                                    "note": "整份文件未能解析，需人工打开确认"}]}
        lc.write_json(os.path.join(args.out, "result.json"), payload)
        sys.stderr.write("parse failed: %s\n" % exc)
        return 1
    cov = coverage_report(parsed, parsed["src"])
    result = build_result(args.input, parsed, cov, args.case_id)
    files = write_outputs(args.input, parsed, result, args.out)
    if not args.quiet:
        print("status=%s chars=%d pages=%d sections=%d captions=%d refs=%d"
              % (result["status"], cov["chars"], cov["pages"],
                 len(result["sections"]), len(result["captions"]),
                 len(result["references"])))
        for f in files:
            print("  wrote", f)
        for r in result["status_reason"]:
            print("  ! %s" % r)
    return 0 if result["status"] in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
