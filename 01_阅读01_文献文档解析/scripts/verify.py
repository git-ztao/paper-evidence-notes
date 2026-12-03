"""Independent check of a finished result: do the quotes still hold?

verify.py re-reads the *artifact* rather than the parser's memory. For every
block it re-slices full_text.md with the recorded span, recomputes the SHA-1
and compares; then it re-parses the source PDF and proves the block's text
really occurs on the page it claims. A block that moved, was edited by hand,
or was assembled from a neighbouring page therefore fails.

    python verify.py --input paper.pdf --out out_dir
    python verify.py --input paper.pdf --out out_dir --json

Exit code: 0 all checks pass, 1 mismatches, 2 cannot verify (missing input).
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

import lib_common as lc                                 # noqa: E402


def sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def squash(text):
    return re.sub(r"\s+", "", text)


def load(out_dir):
    rj = os.path.join(out_dir, "result.json")
    fj = os.path.join(out_dir, "full_text.md")
    if not os.path.exists(rj):
        return None, None, "result.json missing"
    if not os.path.exists(fj):
        return None, None, "full_text.md missing"
    with io.open(rj, encoding="utf-8") as fh:
        result = json.load(fh)
    with io.open(fj, encoding="utf-8") as fh:
        full_text = fh.read()
    return result, full_text, None


def page_haystack(path, max_pages=400, ocr_lang=None, tessdata=None):
    """Re-read the source, independently of the pipeline, page by page."""
    ext = os.path.splitext(path)[1].lower()
    if ext != ".pdf":
        text, _fmt = lc.read_document(path)
        return {1: (squash(text),)}, None
    import layout as ly
    from extract import load_pdf
    doc, _ = load_pdf(path, max_pages, ocr_lang, tessdata)
    out = {}
    for page in doc.pages:
        lines = ly.build_lines(page)
        ordered, _gutter = ly.order_lines(lines, page.width)
        # accept membership in either the reading order or the raw order, so a
        # mismatch means "wrong page", not "different but valid ordering"
        out[page.index] = (squash("".join(l.text for l in ordered)),
                           squash("".join(l.text for l in lines)))
    return out, doc


def verify(input_path, out_dir, tessdata=None):
    result, full_text, err = load(out_dir)
    if err:
        return {"ok": False, "error": err, "checks": []}
    checks = []
    problems = []

    import extract
    declared_sha = (result.get("input") or {}).get("sha256")
    actual_sha = extract.file_sha256(input_path)
    checks.append({"name": "source_bytes", "ok": declared_sha == actual_sha})
    if declared_sha != actual_sha:
        problems.append({"type": "source_digest_mismatch"})

    blocks = int(result.get("integrity", {}).get("blocks") or 0)
    spans = 0
    bad_span = 0
    bad_sha = 0
    for sec in result.get("sections", []):
        for para in sec.get("paragraphs", []):
            span = para.get("span")
            if not span:
                continue
            spans += 1
            a, b = int(span[0]), int(span[1])
            got = full_text[a:b] if 0 <= a <= b <= len(full_text) else ""
            if got != para.get("text", ""):
                bad_span += 1
                if bad_span <= 3:
                    problems.append({"type": "span_shift", "page": para.get("page"),
                                     "expected": para.get("text", "")[:50],
                                     "got": got[:50]})
            elif sha1(got) != sha1(para.get("text", "")):
                bad_sha += 1
    checks.append({"name": "span_reslice", "checked": spans,
                   "failed": bad_span, "ok": bad_span == 0})
    checks.append({"name": "quote_hash", "checked": spans - bad_span,
                   "failed": bad_sha, "ok": bad_sha == 0})

    declared = result.get("integrity", {}).get("full_text_sha1")
    actual = sha1(full_text)
    checks.append({"name": "full_text_sha1", "declared": declared,
                   "actual": actual, "ok": declared == actual})

    wanted_pages = (result.get("input") or {}).get("pages")
    cap = wanted_pages if type(wanted_pages) is int and 0 < wanted_pages <= 10000 else 400
    ocr_lang = result.get("ocr_language")
    if declared_sha == actual_sha:
        replay = extract.parse(input_path, max_pages=cap, ocr_lang=ocr_lang, tessdata=tessdata)
        expected = extract.build_result(input_path, replay, extract.coverage_report(replay, replay["src"]),
                                        case_id=result.get("case_id"))
        for field in ("sections", "captions", "tables", "references", "formulas", "footnotes", "removed_margins",
                      "unreadable_pages", "integrity", "coverage", "document", "page_recovery"):
            if result.get(field) != expected[field]:
                problems.append({"type": "source_replay_mismatch", "field": field})
        same_text = replay["full_text"] == full_text
        checks.append({"name": "source_replayed_text", "ok": same_text})
        if not same_text:
            problems.append({"type": "source_replay_mismatch", "field": "full_text.md"})
        try:
            with io.open(os.path.join(out_dir, "blocks.jsonl"), encoding="utf-8") as inp:
                exported = [json.loads(line) for line in inp]
            expected_blocks = [{key: p[key] for key in ("page", "role", "level", "baselines", "text", "span")}
                               for p in replay["paras"]]
            ledger_ok = exported == expected_blocks
        except (OSError, ValueError):
            ledger_ok = False
        checks.append({"name": "block_ledger_replay", "ok": ledger_ok})
        if not ledger_ok:
            problems.append({"type": "ledger_missing_or_modified"})

    hay, doc = page_haystack(input_path, cap, ocr_lang, tessdata)
    miss = 0
    probed = 0
    for sec in result.get("sections", []):
        for para in sec.get("paragraphs", []):
            text = squash(para.get("text", ""))
            if len(text) < 12:
                continue
            probed += 1
            needle = text[:36]
            page = int(para.get("page") or 0)
            options = hay.get(page) or ("", "")
            if needle and not any(needle in opt for opt in options):
                miss += 1
                if miss <= 3:
                    problems.append({"type": "page_mismatch", "page": page,
                                     "block": para.get("text", "")[:60]})
    checks.append({"name": "page_membership", "checked": probed,
                   "failed": miss, "ok": miss == 0})

    for table in result.get("tables", []):
        span = table.get("span")
        if not span:
            continue
        a, b = int(span[0]), int(span[1])
        block = full_text[a:b] if 0 <= a <= b <= len(full_text) else ""
        ok = block.startswith("<!-- table p%d" % table.get("page", -1))
        checks.append({"name": "table_span", "page": table.get("page"),
                       "ok": ok})
        if not ok:
            problems.append({"type": "table_span", "page": table.get("page")})

    empty_runs = 0
    if doc is not None:
        for page in doc.pages:
            if not page.runs:
                empty_runs += 1
    if empty_runs and not result.get("unreadable_pages"):
        checks.append({"name": "unreadable_declared", "ok": False,
                       "note": "%d 页无文本层但结果未声明" % empty_runs})
        problems.append({"type": "unreadable_undeclared", "pages": empty_runs})
    else:
        checks.append({"name": "unreadable_declared", "ok": True})

    ok = all(c.get("ok") for c in checks) and not problems
    return {"ok": ok, "blocks": blocks, "checks": checks,
            "problems": problems, "status": result.get("status")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="verify a finished parse")
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--tessdata", help="Same local data used during OCR extraction")
    args = ap.parse_args(argv)
    if not os.path.exists(args.input):
        sys.stderr.write("input not found: %s\n" % args.input)
        return 2
    try:
        report = verify(args.input, args.out, args.tessdata)
    except (OSError, ValueError, TypeError, IndexError, KeyError) as exc:
        report = {"ok": False, "error": str(exc), "checks": []}
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    else:
        verdict = "PASS" if report.get("ok") else "FAIL"
        sys.stdout.write("verify: %s  blocks=%d\n" % (verdict, report.get("blocks", 0)))
        for c in report.get("checks", []):
            flag = "ok " if c.get("ok") else "BAD"
            detail = " ".join("%s=%s" % (k, v) for k, v in c.items()
                              if k not in ("ok", "name"))
            sys.stdout.write("  [%s] %-18s %s\n" % (flag, c["name"], detail))
        for p in report.get("problems", [])[:6]:
            sys.stdout.write("  ! %s\n" % json.dumps(p, ensure_ascii=False))
    if report.get("error"):
        sys.stderr.write("cannot verify: %s\n" % report["error"])
        return 2
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
