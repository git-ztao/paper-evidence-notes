"""Load research material into citable blocks, whatever the file format.

A knowledge graph is only as good as its evidence, so everything here keeps
position information: for a PDF that is page + character offset inside the
page's reading-order text; for plain text it is line + character offset. The
graph builder never invents a quote -- it can only point at a block that this
module produced.
"""

import csv
import hashlib
import io
import json
import os
import re

TEXT_EXT = (".txt", ".md", ".markdown", ".tex", ".csv", ".tsv", ".json",
            ".yaml", ".yml", ".bib", ".log")


class Block(object):
    __slots__ = ("doc", "page", "text", "start", "index", "kind", "location")

    def __init__(self, doc, page, text, start, index, kind="body", location=None):
        self.doc, self.page, self.text = doc, page, text
        self.start, self.index, self.kind = start, index, kind
        self.location = location or {}

    def ref(self):
        ref = {"doc": self.doc, "source_id": self.doc, "offset": self.start,
               "block": self.index, **self.location}
        if self.page is not None:
            ref["page"] = self.page
        return ref

    def __repr__(self):
        return "Block(%s p%s #%d)" % (self.doc, self.page, self.index)


def _split_sentences(text):
    parts = re.split(r"(?<=[。！？!?；;])|(?<=\.)\s+", text)
    out = []
    pos = 0
    for part in parts:
        if not part:
            continue
        idx = text.find(part, pos)
        out.append((part, idx if idx >= 0 else pos))
        pos = (idx if idx >= 0 else pos) + len(part)
    return out


def blocks_from_text(doc, text):
    """Split plain text into paragraph blocks, then into sentences."""
    blocks = []
    cursor = 0
    index = 0
    section = ""
    for para in re.split(r"\n\s*\n", text):
        stripped = para.strip()
        if not stripped:
            cursor += len(para)
            continue
        at = text.find(stripped, cursor)
        if at < 0:
            at = cursor
        for sentence, offset in _split_sentences(stripped):
            if not sentence.strip():
                continue
            lead = len(sentence) - len(sentence.lstrip())
            start = at + offset + lead
            if sentence.lstrip().startswith("#"):
                section = sentence.lstrip().lstrip("#").strip()
            blocks.append(Block(doc, None, sentence.strip(), start, index,
                                location={"line": text.count("\n", 0, start) + 1,
                                          "section": section or None}))
            index += 1
        cursor = at + len(stripped)
    return blocks


def blocks_from_pdf(doc, path, max_pages=200):
    import pdfread
    import layout as ly
    parsed = pdfread.PDFDocument(path, max_pages=max_pages)
    blocks = []
    index = 0
    for page in parsed.pages:
        lines = ly.build_lines(page)
        ordered, _gutter = ly.order_lines(lines, page.width)
        text = "\n".join(l.text for l in ordered)
        for sentence, offset in _split_sentences(text):
            if not sentence.strip():
                continue
            lead = len(sentence) - len(sentence.lstrip())
            blocks.append(Block(doc, page.index, sentence.strip(), offset + lead, index))
            index += 1
    return blocks, list(parsed.notes)


def read_text_file(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        return _read_docx(path)
    with io.open(path, encoding="utf-8-sig", errors="replace") as fh:
        return fh.read()


def _read_docx(path):
    import zipfile
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8", "replace")
    parts = []
    for m in re.finditer(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|</w:p>", xml, re.S):
        parts.append(m.group(1) if m.group(1) is not None else "\n\n")
    text = "".join(parts)
    for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">")):
        text = text.replace(a, b)
    return re.sub(r"\n{3,}", "\n\n", text)


def load_material(paths, max_pages=200):
    """Return (blocks, doc_meta). Unreadable files are reported, not skipped."""
    blocks = []
    meta = []
    for path in paths:
        doc = os.path.basename(path)
        ext = os.path.splitext(path)[1].lower()
        entry = {"doc": doc, "path": path, "kind": ext.lstrip("."), "notes": []}
        try:
            h = hashlib.sha256()
            with open(path, "rb") as input_file:
                for chunk in iter(lambda: input_file.read(128 * 1024), b""):
                    h.update(chunk)
            entry["asset_sha256"] = h.hexdigest()
            entry["source_id"] = doc
            if ext == ".pdf":
                found, notes = blocks_from_pdf(doc, path, max_pages)
                entry["notes"] = notes
            elif ext in TEXT_EXT or ext == ".docx":
                found = blocks_from_text(doc, read_text_file(path))
            else:
                entry["error"] = "unsupported input: %s" % ext
                found = []
        except Exception as exc:                       # noqa: BLE001
            entry["error"] = "%s: %s" % (type(exc).__name__, exc)
            found = []
        entry["blocks"] = len(found)
        for row in found:
            row.location.update(asset=os.path.basename(path), asset_sha256=entry.get("asset_sha256"))
        blocks.extend(found)
        meta.append(entry)
    return blocks, meta


# --------------------------------------------------------------- utilities

def norm_space(text):
    return re.sub(r"\s+", " ", text or "").strip()


def evidence_location(ev):
    if ev.get("paragraph_id"):
        return "%s JATS %s" % (ev.get("source_id", ev.get("doc", "")), ev["paragraph_id"])
    if ev.get("page") is not None:
        return "%s PDF p%s" % (ev.get("doc", ""), ev["page"])
    if ev.get("line") is not None:
        return "%s line %s" % (ev.get("doc", ""), ev["line"])
    return str(ev.get("doc") or "—")


def read_json(path, default=None):
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:                                  # noqa: BLE001
        return default


def write_json(path, obj):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def write_text(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_csv(path, header, rows):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
