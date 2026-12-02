#!/usr/bin/env python3
"""Build local, reproducible evidence anchors and report gaps in source coverage."""

import argparse
import csv
import hashlib
import importlib
from pathlib import Path
import json
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile

VERSION = "1.0.0"
FORMAT = {
    ".pdf": "pdf", ".docx": "docx", ".md": "markdown", ".markdown": "markdown",
    ".txt": "text", ".rst": "text", ".csv": "csv", ".tsv": "tsv", ".json": "json",
}
SOURCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}\Z")
PAGE_SELECTOR = re.compile(r"[1-9][0-9]*(?:-[1-9][0-9]*)?\Z")
CAPTION = re.compile(r"^(?:fig(?:ure)?\.?\s*|table\s+|图\s*|表\s*)[A-Z]?\d+", re.I)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"


class ExtractionError(Exception):
    def __init__(self, code, text, status="unreadable"):
        super().__init__(text)
        self.code = code
        self.status = status


def add_warning(manifest, code, detail=None, **other):
    issue = {"code": code, **other}
    if detail:
        issue["detail"] = detail
    manifest["warnings"].append(issue)


def anchor(source_id, suffix, locator, text, kind="block", heading=None, flags=None):
    row = {"id": f"{source_id}-{suffix}", "source_id": source_id,
           "locator": locator, "text": text, "kind": kind}
    if heading:
        row["heading"] = heading
    if flags:
        row["flags"] = flags
    return row


def text_anchor(source_id, index, locator, text, kind, stack=()):
    return anchor(source_id, f"t{index:04d}", locator, text, kind,
                  [title for _, title in stack])


def read_utf8(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeError as error:
        raise ExtractionError("invalid_text_encoding", "Expected UTF-8, optionally with BOM.") from error


def text_records(path, source_id, markdown):
    lines = read_utf8(path).splitlines()
    buffered, stack = [], []
    start = 0
    fence = None
    heading_pattern = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
    fence_pattern = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)$")

    def entry(first, last, value, kind):
        return text_anchor(source_id, first, {"line_start": first, "line_end": last},
                           value, kind, stack)

    for number, line in enumerate(lines, 1):
        marker = fence_pattern.match(line) if markdown else None
        if marker and (fence is None or (marker[1][0] == fence[0] and
                                        len(marker[1]) >= len(fence) and not marker[2].strip())):
            fence = marker[1] if fence is None else None
            if not buffered:
                start = number
            buffered.append(line)
            continue
        match = heading_pattern.match(line) if markdown and fence is None else None
        if match or (not line.strip() and fence is None):
            if buffered:
                yield entry(start, number - 1, "\n".join(buffered), "paragraph")
                buffered = []
            if match:
                level = len(match[1])
                stack[:] = [(n, title) for n, title in stack if n < level]
                stack.append((level, re.sub(r"[ \t]+#+[ \t]*$", "", match[2]).strip()))
                yield entry(number, number, line, "heading")
        else:
            if not buffered:
                start = number
            buffered.append(line)
    if buffered:
        yield entry(start, len(lines), "\n".join(buffered), "paragraph")


def docx_xml(archive, name, maximum):
    info = archive.getinfo(name)
    if info.file_size > maximum:
        raise ExtractionError("oversize_ooxml_part", f"{name} exceeds the XML part limit.")
    raw = archive.read(info)
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", raw.replace(b"\x00", b""), re.I):
        raise ExtractionError("unsupported_ooxml_xml", "Skipped XML declarations of document types or entities.")
    return ET.fromstring(raw)


def docx_text(node):
    pieces = []
    skipped = {W + name for name in ("del", "moveFrom", "pPr", "rPr", "instrText", "drawing", "pict", "object")}
    special = {W + "tab": "\t", W + "br": "\n", W + "cr": "\n", W + "noBreakHyphen": "\u2011"}
    for child in node:
        if child.tag in skipped:
            continue
        if child.tag in (W + "t", M + "t"):
            pieces.append(child.text or "")
        elif child.tag in special:
            pieces.append(special[child.tag])
        else:
            pieces.append(docx_text(child))
    return "".join(pieces)


def docx_blocks(node):
    wrappers = {W + name for name in ("sdt", "sdtContent", "customXml", "ins", "moveTo")}
    for child in node:
        if child.tag in (W + "p", W + "tbl"):
            yield child
        elif child.tag in wrappers:
            yield from docx_blocks(child)


def docx_records(path, source_id, manifest):
    part = "word/document.xml"
    with ZipFile(path) as archive:
        names = set(archive.namelist())
        root = docx_xml(archive, part, 40 * 1024 * 1024)
        styles = {}
        if "word/styles.xml" in names:
            style_root = docx_xml(archive, "word/styles.xml", 5 * 1024 * 1024)
            for style in style_root.findall(W + "style"):
                outline = style.find(f"{W}pPr/{W}outlineLvl")
                if outline is not None:
                    styles[style.get(W + "styleId")] = outline.get(W + "val")
        extra = sorted(n for n in names if re.fullmatch(r"word/(footnotes|endnotes|header\d+|footer\d+)\.xml", n))
        if extra:
            add_warning(manifest, "ooxml_other_parts_not_indexed", parts=extra)
        if any(x.tag in (W + "drawing", W + "pict", W + "object", M + "oMath", M + "oMathPara") for x in root.iter()):
            add_warning(manifest, "ooxml_visual_review", "Verify images, text boxes, objects, and equation layout in the original.")
        if any(x.tag in (W + "ins", W + "del", W + "moveFrom", W + "moveTo") for x in root.iter()):
            add_warning(manifest, "revision_view", "Index includes inserted and moved-to text. Review tracked changes if relevant.")
        if root.find(f".//{W}numPr") is not None:
            add_warning(manifest, "ooxml_list_markers_not_indexed", "Read automatic numbering and printed pages in a rendered original.")
        if root.find(f".//{W}tbl/{W}tr/{W}tc/{W}tbl") is not None:
            add_warning(manifest, "ooxml_nested_tables_not_indexed")
        body = root.find(W + "body")
        if body is None:
            raise ExtractionError("missing_ooxml_body", "A main DOCX document body was not found.")
        paragraph_number = table_number = block_number = 0
        stack = []
        for item in docx_blocks(body):
            if item.tag == W + "p":
                paragraph_number += 1
                block_number += 1
                value = docx_text(item)
                if not value.strip():
                    continue
                outline = item.find(f"{W}pPr/{W}outlineLvl")
                style_element = item.find(f"{W}pPr/{W}pStyle")
                style_name = style_element.get(W + "val", "") if style_element is not None else ""
                level = outline.get(W + "val") if outline is not None else styles.get(style_name)
                built_in = re.fullmatch(r"Heading([1-9])", style_name, re.I)
                if level is None and built_in:
                    level = str(int(built_in[1]) - 1)
                kind = "paragraph"
                if level in "0 1 2 3 4 5 6 7 8".split():
                    depth = int(level)
                    stack[:] = [(n, label) for n, label in stack if n < depth]
                    stack.append((depth, value.strip()))
                    kind = "heading"
                locator = {"part": part, "paragraph": paragraph_number}
                yield text_anchor(source_id, block_number, locator, value, kind, stack)
            else:
                table_number += 1
                if item.find(f".//{W}gridSpan") is not None or item.find(f".//{W}vMerge") is not None:
                    add_warning(manifest, "ooxml_merged_cells", table=table_number)
                for row_number, row in enumerate(item.findall(W + "tr"), 1):
                    block_number += 1
                    cells = [
                        "\n".join(docx_text(p) for p in docx_blocks(cell) if p.tag == W + "p")
                        for cell in row.findall(W + "tc")
                    ]
                    value = "\t".join(cells)
                    if value.strip():
                        locator = {"part": part, "table": table_number, "row": row_number}
                        yield text_anchor(source_id, block_number, locator, value, "table_row", stack)


def delimited_records(path, source_id, delimiter):
    csv.field_size_limit(1_000_000)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        previous_line = 0
        for row_number, values in enumerate(reader, 1):
            value = "\t".join(values)
            if value.strip():
                locator = {"row": row_number, "line_start": previous_line + 1, "line_end": reader.line_num}
                yield text_anchor(source_id, row_number, locator, value, "row")
            previous_line = reader.line_num


def json_records(path, source_id):
    def unique_pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ExtractionError("duplicate_json_key", "JSON property names must be unique for pointers.")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    def leaves(value, pointer=""):
        if isinstance(value, dict) and value:
            for key, child in value.items():
                yield from leaves(child, pointer + "/" + key.replace("~", "~0").replace("/", "~1"))
        elif isinstance(value, list) and value:
            for i, child in enumerate(value):
                yield from leaves(child, f"{pointer}/{i}")
        else:
            yield pointer, value if isinstance(value, str) else json.dumps(value, allow_nan=False)

    data = json.loads(read_utf8(path), object_pairs_hook=unique_pairs, parse_constant=reject_constant,
                      parse_float=str, parse_int=str)
    for number, (pointer, item) in enumerate(leaves(data), 1):
        if item.strip():
            yield text_anchor(source_id, number, {"pointer": pointer}, item, "value")


def parse_ranges(raw):
    if raw is None:
        return None
    ranges = []
    for part in raw.split(","):
        part = part.strip()
        if not PAGE_SELECTOR.fullmatch(part) or len(part) > 22:
            raise ValueError("Use 1-based pages or ascending ranges, for example 1-4,9.")
        values = list(map(int, part.split("-")))
        if values[0] > values[-1]:
            raise ValueError("Page ranges must ascend.")
        ranges.append([values[0], values[-1]])
    return merge_ranges(ranges)


def merge_ranges(ranges):
    merged = []
    for a, b in sorted(ranges):
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def not_in(ranges, total):
    start, skipped = 1, []
    for a, b in ranges:
        if start < a:
            skipped.append([start, a - 1])
        start = b + 1
    if start <= total:
        skipped.append([start, total])
    return skipped


def page_numbers(ranges, limit):
    for a, b in ranges:
        available = min(limit, b - a + 1)
        yield from range(a, a + available)
        limit -= available
        if limit <= 0:
            return


def split_pdf_text(value):
    return [(segment.strip("\r\n\f"), None) for segment in re.split(r"\n[ \t]*\n", value)
            if segment.strip()]


def mupdf_open(path):
    try:
        package = importlib.import_module("pymupdf")
    except ImportError:
        package = importlib.import_module("fitz")
    document = package.open(str(path))
    try:
        if document.needs_pass or document.is_encrypted:
            raise ExtractionError("encrypted_pdf", "The PDF requires credentials.")
        if document.metadata.get("encryption") and not (document.permissions & package.PDF_PERM_COPY):
            raise ExtractionError("permission_restricted_pdf", "The PDF restricts text copying.")
        has_labels = bool(document.get_page_labels()) if hasattr(document, "get_page_labels") else False

        def read(number):
            page = document[number - 1]
            blocks = []
            has_image = False
            for block in page.get_text("blocks", sort=False):
                if block[6] == 0 and block[4].strip():
                    bbox = [round(float(coordinate), 2) for coordinate in block[:4]]
                    blocks.append((block[4].strip("\r\n\f"), bbox))
                elif block[6] == 1:
                    has_image = True
            return blocks, {"label": page.get_label() if has_labels else None,
                            "width": page.rect.width, "has_image": has_image}

        return document.page_count, str(getattr(package, "VersionBind", "unknown")), read, document.close
    except Exception:
        document.close()
        raise


def pypdf_open(path):
    package = importlib.import_module("pypdf")
    stream = path.open("rb")
    try:
        reader = package.PdfReader(stream)
        if reader.is_encrypted:
            raise ExtractionError("encrypted_pdf", "The PDF is encrypted.")
        labels = reader.page_labels if "/PageLabels" in reader.trailer["/Root"] else None

        def read(number):
            page = reader.pages[number - 1]
            try:
                value = page.extract_text(extraction_mode="layout")
            except TypeError:
                value = page.extract_text()
            return split_pdf_text(value or ""), {"label": labels[number - 1] if labels else None}

        return len(reader.pages), str(package.__version__), read, stream.close
    except Exception:
        stream.close()
        raise


def poppler_open(path, timeout):
    info_executable = shutil.which("pdfinfo")
    text_executable = shutil.which("pdftotext")
    if not info_executable or not text_executable:
        raise ImportError("Poppler requires pdfinfo and pdftotext on PATH.")

    def run(command):
        return subprocess.run(command, capture_output=True, check=False, timeout=timeout)

    info = run([info_executable, str(path)])
    if info.returncode:
        if "password" in info.stderr.decode("utf-8", errors="replace").lower():
            raise ExtractionError("encrypted_pdf", "The PDF requires credentials.")
        raise RuntimeError(f"pdfinfo exited {info.returncode}")
    output = info.stdout.decode("utf-8", errors="replace")
    if re.search(r"^Encrypted:\s*yes[^\r\n]*copy:no\b", output, re.M | re.I):
        raise ExtractionError("permission_restricted_pdf", "The PDF restricts text copying.")
    count = re.search(r"^Pages:\s*(\d+)\b", output, re.M)
    if not count:
        raise RuntimeError("pdfinfo did not report the physical page count")
    tool = run([text_executable, "-v"])
    version = re.search(rb"version\s+([\w.-]+)", tool.stderr + tool.stdout)
    version = version[1].decode("ascii", errors="replace") if version else "unknown"

    def read(number):
        value = str(number)
        result = run([text_executable, "-f", value, "-l", value,
                      "-layout", "-enc", "UTF-8", "-nopgbrk", str(path), "-"])
        if result.returncode:
            raise RuntimeError(f"pdftotext exited {result.returncode}")
        return split_pdf_text(result.stdout.decode("utf-8", errors="replace")), {}

    return int(count[1]), version, read, lambda: None


def possible_columns(blocks, width):
    if width:
        midpoint = width / 2
        margin = width * 0.018
        substantial = [box for text, box in blocks if box and len(text.strip()) >= 90]
        left = [box for box in substantial if box[2] <= midpoint + margin]
        right = [box for box in substantial if box[0] >= midpoint - margin]
        return any(min(a[3], b[3]) - max(a[1], b[1]) > 24 for a in left for b in right)
    return sum(
        bool(re.search(r"\S.{16,}\S[ \t]{7,}\S.{16,}\S", line.strip()))
        for value, _ in blocks for line in value.splitlines()
    ) >= 3


def garbled(value):
    bad = sum(c == "\ufffd" or unicodedata.category(c) in {"Co", "Cs", "Cc"} for c in value if not c.isspace())
    return bad >= 3 and bad > 0.02 * len(value)


def open_pdf(path, manifest, args):
    openers = {"pymupdf": lambda: mupdf_open(path), "poppler": lambda: poppler_open(path, args.timeout),
               "pypdf": lambda: pypdf_open(path)}
    failures = []
    for backend in openers if args.backend == "auto" else [args.backend]:
        try:
            total, version, read, close = openers[backend]()
        except ExtractionError:
            manifest["backend"] = backend
            raise
        except Exception as error:
            failures.append({"backend": backend, "reason": type(error).__name__, "detail": str(error)[:240]})
        else:
            manifest.update(backend=backend, backend_version=version)
            if failures:
                add_warning(manifest, "pdf_backend_fallback", skipped=failures)
            return total, read, close
    for failure in failures:
        add_warning(manifest, "pdf_backend_open_failed", **failure)
    raise ExtractionError("pdf_unavailable", "No available requested PDF backend opened the source.")


def pdf_records(path, source_id, manifest, args):
    coverage = manifest["coverage"]
    requested = args.page_specs
    coverage.update(total_pages=None, requested_ranges=requested, selected_ranges=[], read_pages=[],
                    indexed_pages=[], failed_pages=[], sparse_pages=[], garbled_pages=[],
                    possible_column_pages=[], unrequested_ranges=[], unprocessed_selected_ranges=[])
    total, read, close = open_pdf(path, manifest, args)
    try:
        coverage["total_pages"] = total
        coverage["requested_ranges"] = requested if requested is not None else ([[1, total]] if total else [])
        if requested is not None and any(b > total for _, b in requested):
            add_warning(manifest, "page_request_outside_source", total_pages=total)
            manifest["_incomplete"] = True
        selected = merge_ranges((a, min(b, total)) for a, b in coverage["requested_ranges"] if a <= total)
        coverage["selected_ranges"] = selected
        coverage["unrequested_ranges"] = not_in(selected, total)
        processed = []
        started = time.monotonic()
        for number in page_numbers(selected, args.max_pages):
            if time.monotonic() - started >= args.time_budget:
                add_warning(manifest, "time_budget_reached", seconds=args.time_budget)
                break
            processed.append(number)
            try:
                blocks, metadata = read(number)
            except Exception as error:
                coverage["failed_pages"].append(number)
                add_warning(manifest, "page_extraction_failed", str(error)[:220],
                            page=number, reason=type(error).__name__)
                continue
            coverage["read_pages"].append(number)
            conditions = (("sparse_pages", "sparse_text",
                           sum(c.isalnum() for value, _ in blocks for c in value) < 32),
                          ("garbled_pages", "possible_garbled_text",
                           any(garbled(value) for value, _ in blocks)),
                          ("possible_column_pages", "possible_column_or_table_layout",
                           possible_columns(blocks, metadata.get("width"))))
            flags = []
            for property_name, flag, applies in conditions:
                if applies:
                    coverage[property_name].append(number)
                    flags.append(flag)
            if metadata.get("has_image"):
                flags.append("image_on_page")
            if sum(len(value) for value, _ in blocks) + manifest["indexed_characters"] > args.max_chars:
                add_warning(manifest, "character_budget_reached", page=number, limit=args.max_chars)
                processed.pop()
                break
            if blocks:
                coverage["indexed_pages"].append(number)
            for block_number, (value, bbox) in enumerate(blocks, 1):
                locator = {"page": number, "block": block_number}
                if metadata.get("label"):
                    locator["page_label"] = metadata["label"]
                if bbox:
                    locator.update(bbox=bbox, bbox_scheme="pymupdf-page-points")
                kind = "caption_candidate" if CAPTION.match(value.strip()) else "block"
                yield anchor(source_id, f"p{number:04d}-b{block_number:04d}", locator, value, kind, flags=flags)

        remaining = not_in(merge_ranges((n, n) for n in processed), total)
        coverage["unprocessed_selected_ranges"] = [
            [max(a, c), min(b, d)] for a, b in selected for c, d in remaining if max(a, c) <= min(b, d)
        ]
        if any(coverage[key] for key in ("unrequested_ranges", "unprocessed_selected_ranges", "failed_pages",
                                         "sparse_pages", "garbled_pages")):
            manifest["_incomplete"] = True
        for key, code, detail in (
            ("sparse_pages", "sparse_or_scan_candidate", "Render these pages to distinguish scans, sparse text, and blanks."),
            ("garbled_pages", "garbled_text_candidate", "Inspect these pages visually or try a separate installed backend."),
            ("possible_column_pages", "column_or_table_layout_candidate", "Confirm the original reading order and headers."),
            ("unprocessed_selected_ranges", "selected_pages_unprocessed", "Resume the listed physical page ranges in a separate directory."),
        ):
            if coverage[key]:
                add_warning(manifest, code, detail, coverage_key=key)
        add_warning(manifest, "pdf_visual_review", "Text anchors do not certify figure axes, cell placement, equations, or reading order.")
    finally:
        close()


def file_sha256(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for piece in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(piece)
    return result.hexdigest()


def write_json(path, value):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False,
                                     dir=path.parent, prefix=path.name + ".") as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, ensure_ascii=True, allow_nan=False, indent=2)
        stream.write("\n")
    temporary.replace(path)


def choose_iterator(path, source_id, source_format, manifest, args):
    if source_format == "pdf":
        return pdf_records(path, source_id, manifest, args)
    manifest.update(backend="python-stdlib", backend_version=VERSION)
    if source_format in {"markdown", "text"}:
        return text_records(path, source_id, source_format == "markdown")
    if source_format == "docx":
        return docx_records(path, source_id, manifest)
    if source_format in {"csv", "tsv"}:
        return delimited_records(path, source_id, "," if source_format == "csv" else "\t")
    return json_records(path, source_id)


def index_source(args):
    path, destination, source_id = args.input.resolve(), args.out.resolve(), args.id
    source_format = FORMAT.get(path.suffix.lower())
    manifest = {
        "schema_version": 1, "indexer_version": VERSION, "source_id": source_id, "path": str(path),
        "format": source_format, "sha256": None, "size_bytes": None, "backend": None,
        "backend_version": None, "status": "failed", "anchor_count": 0, "indexed_characters": 0,
        "coverage": {}, "warnings": [], "_incomplete": False,
    }
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / "anchors.jsonl"
    if path in {target.resolve(), (destination / "manifest.json").resolve()}:
        raise ValueError("Source path must not be one of the output files.")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False,
                                     dir=destination, prefix="anchors.jsonl.") as stream:
        temporary = Path(stream.name)
        try:
            manifest["size_bytes"] = path.stat().st_size
            if not path.is_file():
                raise ExtractionError("source_is_not_file", "The selected source is not a regular file.")
            if source_format is None:
                raise ExtractionError("unsupported_format", f"Unsupported extension: {path.suffix or '(none)'}")
            if args.page_specs is not None and source_format != "pdf":
                raise ExtractionError("pages_require_pdf", "Use --pages only with a PDF.", "failed")
            limit = args.max_input_mib if source_format == "pdf" else min(args.max_input_mib, 32)
            if manifest["size_bytes"] > limit * 1024 * 1024:
                raise ExtractionError("input_size_limit", f"Source exceeds {limit} MiB.")
            manifest["sha256"] = file_sha256(path)
            iterator = choose_iterator(path, source_id, source_format, manifest, args)
            try:
                for row in iterator:
                    length = len(row["text"])
                    if manifest["indexed_characters"] + length > args.max_chars:
                        add_warning(manifest, "character_budget_reached", first_unindexed_locator=row["locator"],
                                    limit=args.max_chars)
                        manifest["_incomplete"] = True
                        break
                    stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
                    manifest["anchor_count"] += 1
                    manifest["indexed_characters"] += length
            finally:
                iterator.close()
            if source_format != "pdf":
                manifest["coverage"].update(indexed_anchors=manifest["anchor_count"],
                                            reached_end=not manifest["_incomplete"])
            if manifest["anchor_count"] == 0:
                raise ExtractionError("no_text_anchors", "No text anchors were produced. Inspect the original material.")
            if source_format == "docx" and any(issue["code"] in {
                "ooxml_other_parts_not_indexed", "ooxml_nested_tables_not_indexed"
            } for issue in manifest["warnings"]):
                manifest["_incomplete"] = True
            manifest["status"] = "partial" if manifest["_incomplete"] else "success"
        except FileNotFoundError:
            manifest["status"] = "missing"
            add_warning(manifest, "source_missing", "Source file was not found.")
        except ExtractionError as error:
            manifest["status"] = "partial" if manifest["anchor_count"] else error.status
            add_warning(manifest, error.code, str(error))
        except UnicodeError:
            manifest["status"] = "partial" if manifest["anchor_count"] else "unreadable"
            add_warning(manifest, "invalid_text_encoding", "The indexed text is not valid UTF-8.")
        except (OSError, ValueError, RuntimeError, BadZipFile, ET.ParseError, KeyError, csv.Error) as error:
            manifest["status"] = "partial" if manifest["anchor_count"] else "failed"
            add_warning(manifest, "source_extraction_failed", str(error)[:300], reason=type(error).__name__)
    if source_format != "pdf":
        manifest["coverage"].setdefault("indexed_anchors", manifest["anchor_count"])
        manifest["coverage"].setdefault("reached_end", False)
    manifest.pop("_incomplete")
    temporary.replace(target)
    write_json(destination / "manifest.json", manifest)
    return manifest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("--id", required=True, help="Unique source ID, for example S1.")
    cli.add_argument("--out", required=True, type=Path, help="Directory for manifest.json and anchors.jsonl.")
    cli.add_argument("--pages", help="Physical PDF pages, for example 1-4,9.")
    cli.add_argument("--backend", choices=["auto", "pymupdf", "poppler", "pypdf"], default="auto")
    cli.add_argument("--max-pages", type=int, default=120, help="Maximum physical PDF pages per run.")
    cli.add_argument("--max-chars", type=int, default=2_000_000, help="Maximum indexed characters per run.")
    cli.add_argument("--max-input-mib", type=int, default=128, help="Maximum input size. Other inputs have a 32 MiB ceiling.")
    cli.add_argument("--timeout", type=int, default=12, help="Timeout in seconds for one Poppler command.")
    cli.add_argument("--time-budget", type=int, default=75, help="Stop starting new PDF pages after this many seconds.")
    args = cli.parse_args()
    if not SOURCE_ID.fullmatch(args.id):
        cli.error("--id must be 1-48 ASCII letters, digits, dots, underscores, or hyphens, starting with a letter or digit")
    if min(args.max_pages, args.max_chars, args.max_input_mib, args.timeout, args.time_budget) < 1:
        cli.error("limits must be positive")
    try:
        args.page_specs = parse_ranges(args.pages)
        manifest = index_source(args)
    except (OSError, ValueError) as error:
        cli.exit(2, f"index_source: {error}\n")
    summary = {name: manifest[name] for name in ("source_id", "format", "backend", "status", "anchor_count")}
    summary["manifest"] = str(args.out.resolve() / "manifest.json")
    summary["anchors"] = str(args.out.resolve() / "anchors.jsonl")
    summary["warning_codes"] = sorted({issue["code"] for issue in manifest["warnings"]})
    print(json.dumps(summary, ensure_ascii=True))
    return 0 if manifest["anchor_count"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
