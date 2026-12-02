#!/usr/bin/env python3
"""Paper translation ledger and fail-closed exporter; Python 3.10+, stdlib."""
import argparse
from collections import Counter
import hashlib
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

VERSION = "1.0.0"
FIELDS = ("referent", "polarity", "scope", "logic", "quantities_symbols_citations")
KINDS = {"title", "heading", "abstract", "body", "caption", "table_head", "table_cell", "formula", "footnote", "reference", "metadata", "other"}
ANCHOR = re.compile(r"\[\[P\d+:\d+\]\]")
XREF_LABEL = (r"Extended Data\s+Figures?|Supplementary\s+(?:Figs?\.?|Figures?|Tables?|Eqs?\.?|Equations?)|"
              r"Figs?\.?|Figures?|Tables?|Eqs?\.?|Equations?|Sections?")
XREF_NUM = r"(?:\([A-Z]?\d+[a-z]?\)|[A-Z]?\d+[a-z]?)(?:\s*[-–]\s*[A-Z]?\d+[a-z]?)?"
CAPTION = re.compile(r"^(?:\*\*|__)?(?:fig(?:ure)?\.?|table|图|表)\s*[A-Z]?\d+[a-z]?\s*(?:\*\*|__)?[.:：]", re.I)
PATTERNS = {
    "formula": re.compile(r"\$\$[\s\S]+?\$\$|(?<![\\$])\$(?!\$)[^\n$]+?(?<!\\)\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\\begin\{(?:equation\*?|align\*?|math|displaymath)\}[\s\S]+?\\end\{(?:equation\*?|align\*?|math|displaymath)\}|<(?:(?:\w+):)?math\b[\s\S]*?</(?:(?:\w+):)?math\s*>", re.I),
    "identifier": re.compile(r"\b(?:https?://|doi:\s*|10\.\d{4,9}/)[^\s<>\]\['\"，。；）]+(?<![.,;:)])", re.I),
    "citation": re.compile(r"\[(?:\d+[a-z]?(?:\s*[,;\-–—]\s*\d+[a-z]?)*\]|@[^\]\n]+\])|\\(?:cite\w*|ref|eqref)\*?(?:\[[^\]]*\]){0,2}\{[^{}]+\}|\b[A-Z][A-Za-z’'\-]{1,}\s+et\s+al\.\s*\(\d{4}[a-z]?\)|\([A-Z][^()\n]{0,80}\b(?:18|19|20)\d{2}[a-z]?[^()\n]{0,30}\)"),
    "xref": re.compile(r"\b(?:"+XREF_LABEL+r")\s+(?:"+XREF_NUM+r")(?![a-z0-9])|(?:图|表|式)\s*[A-Z]?\d+[a-z]?", re.I),
}
NUM = r"(?:[<>≤≥≈≃~±−+\-]\s*)?\d+(?:[.,]\d+)*(?:[eE][+−\-]?\d+)?(?:\s*[×x]\s*10(?:\^[−+\-]?\d+|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+))?"
UNIT = (r"(?:%|％|‰|°\s?[CFK]?|(?:[fpnumkMGTµμ]?(?:Hz|mol|Pa|eV|N|g|m|s|L|A|V|W|J)|"
        r"pM|nM|µM|μM|mM|K|h|min|d|rpm|kDa|dB|wt\.?%|vol\.?%|bp|kbp|fold)(?![A-Za-z]))")
PATTERNS["quantity"] = re.compile(r"(?<![.A-Za-z0-9_])" + NUM + r"(?:\s*[-–—]\s*" + NUM + r"|\s*±\s*" + NUM + r")?(?:\s*" + UNIT + r"(?:[²³⁻⁺¹⁰⁴⁵⁶⁷⁸⁹]+|\^[−+\-]?\d+)?(?:[ /·*]+" + UNIT + r"(?:[²³⁻⁺¹⁰⁴⁵⁶⁷⁸⁹]+|\^[−+\-]?\d+)?)*|(?P<sup>st|nd|rd|th)?(?=\b|[\u3400-\u9fff]|$))")
PATTERNS["subsup"] = re.compile(r"[\wα-ωΑ-Ω](?:[_^]\{[^{}\n]+\}|[₀-₉ₐ-ₓ⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)+")
PATTERNS["inline_id"] = re.compile(r"(?<![A-Za-z\d_])[A-Za-z][A-Za-z0-9_\-]*\d[A-Za-z0-9_\-]*(?![A-Za-z\d_])")
TERM_ABBR = re.compile(r"\b(?:e\.g\.|i\.e\.|et\s+al\.|vs\.|Fig(?:s)?\.|Eq(?:s)?\.|Tab\.|Dr\.|Prof\.|Mr\.|Mrs\.|Ph\.D\.|cf\.|ref\.|approx\.|[A-Za-z]\.(?=\s+[A-Z]))", re.I)
END = re.compile(r"[.!?。！？]+[\"'’”）)\]]*")


def sha(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")


def tidy(text):
    return re.sub(r"\s+", " ", text).strip()


def md_cells(s):
    return [c.strip() for c in re.split(r"(?<!\\)\|", s.strip().strip("|"))]


def text_blocks(text, source_id):
    rows, section = [], []
    lines = text.splitlines(keepends=True)
    starts, pos = [], 0
    for line in lines:
        starts.append(pos)
        pos += len(line)

    def add(lo, hi, kind, literal=None, cell=None):
        raw = "".join(lines[lo:hi]).strip() if literal is None else literal
        if not raw.strip():
            return
        loc = {"source_id": source_id, "line_start": lo+1, "line_end": hi, "file_start": starts[lo], "file_end": starts[hi-1]+len(lines[hi-1])}
        if cell:
            loc["column"] = cell
        rows.append({"kind": kind, "text": raw, "section": " > ".join(label for _, label in section), "location": loc})

    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        heading = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", s)
        if heading:
            level, label = len(heading[1]), heading[2]
            section = [(h, v) for h, v in section if h < level]
            section.append((level, label))
            add(i, i+1, "title" if not rows and level == 1 else "heading", label)
            i += 1
            continue
        if "|" in s and i+1 < len(lines) and re.fullmatch(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*", lines[i+1].strip()):
            for j, c in enumerate(md_cells(s), 1):
                add(i, i+1, "table_head", c, j)
            i += 2
            while i < len(lines) and "|" in lines[i]:
                for j, c in enumerate(md_cells(lines[i]), 1):
                    add(i, i+1, "table_cell", c, j)
                i += 1
            continue
        if s.startswith(("$$", r"\[", r"\begin{equation")):
            end_re = re.compile(r"\$\$|\\\]|\\end\{equation\*?\}")
            j = i+1
            if not end_re.search(s[2:]):
                while j < len(lines) and not end_re.search(lines[j]):
                    j += 1
                j = min(j+1, len(lines))
            add(i, j, "formula")
            i = j
            continue
        in_refs = bool(section and re.fullmatch(r"(?i)(references|bibliography|works cited|参考文献)", section[-1][1]))
        kind = ("reference" if in_refs else "abstract" if section and section[-1][1].lower() in {"abstract", "摘要"}
                else "caption" if CAPTION.match(s)
                else "footnote" if re.match(r"^\[\^[^\]]+\]:", s) else "body")
        j = i+1
        if not in_refs:
            while j < len(lines) and lines[j].strip() and not re.match(r"^(#{1,6}\s|\[\^\S+\]:|\$\$|\\\[|[|])", lines[j].lstrip()):
                if CAPTION.match(lines[j].lstrip()):
                    break
                j += 1
        add(i, j, kind)
        i = j
    return rows, []


def xtag(el):
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def xfirst(el, key):
    return next((x for x in el if xtag(x) == key), None)


def xinline(el):
    tag = xtag(el)
    if tag in {"inline-formula", "disp-formula"}:
        version = next((x for x in el.iter() if xtag(x) == "tex-math"), None)
        if version is None:
            version = next((x for x in el.iter() if xtag(x) == "math"), None)
        label = xfirst(el, "label")
        if version is not None:
            v = "".join(version.itertext()).strip() if xtag(version) == "tex-math" else ET.tostring(version, encoding="unicode").removesuffix(version.tail or "")
            if xtag(version) == "tex-math" and not v.startswith(("$", "\\(", "\\[", "\\begin")):
                v = "$" + v + "$"
            return (tidy("".join(label.itertext())) + " " if label is not None else "") + v
    if tag in {"sub", "sup"}:
        return "_{" + tidy("".join(el.itertext())) + "}" if tag == "sub" else "^{" + tidy("".join(el.itertext())) + "}"
    return (el.text or "") + "".join(xinline(x) + (x.tail or "") for x in el)


def xml_blocks(text, source_id):
    root = ET.fromstring(text)
    if xtag(root) == "article-set":
        articles = [x for x in root if xtag(x) == "article"]
        if len(articles) != 1:
            raise ValueError("article-set requires choosing exactly one article")
        root = articles[0]
    if xtag(root) != "article":
        raise ValueError("XML auto-ingest expects publisher JATS article XML")
    rows, notes = [], []

    def add(el, path, owner, section, kind, loc=None):
        raw = xinline(el).strip()
        if raw:
            location = {"source_id": source_id, "xml_path": path}
            if owner:
                location["jats_id"] = owner
            if loc:
                location.update(loc)
            rows.append({"kind": kind, "text": raw, "section": " > ".join(section), "location": location})

    def walk(el, path, owner=None, sections=(), mode=None, table_row=None, table_col=None):
        tag = xtag(el)
        owner = el.get("id") or owner
        if tag in {"sub-article", "response", "graphic", "inline-graphic", "supplementary-material", "media"}:
            notes.append({"where": path, "reason": f"{tag} non-body or media content not extracted; inspect visible caption or supplied source separately"})
            if tag != "supplementary-material":
                return
        if tag in {"sec", "abstract", "ref-list"}:
            title = xfirst(el, "title")
            name = tidy(xinline(title)) if title is not None else {"abstract": "Abstract", "ref-list": "References"}.get(tag)
            sections = (*sections, name) if name else sections
            if tag == "abstract":
                mode = "abstract"
        if tag in {"caption", "fn", "thead"}:
            mode = {"caption": "caption", "fn": "footnote", "thead": "table_head"}[tag]
        if tag == "ref":
            add(el, path, owner, sections, "reference")
            return
        if tag in {"article-title", "subtitle", "title", "label", "p", "td", "th", "disp-formula", "kwd", "aff", "attrib", "name", "email", "year"}:
            kind = {"article-title": "title", "subtitle": "title", "title": mode if mode in {"caption", "footnote"} else "heading", "label": "metadata", "p": mode or "body", "td": "table_head" if mode == "table_head" else "table_cell", "th": "table_head", "disp-formula": "formula", "kwd": "metadata", "aff": "metadata", "attrib": "metadata", "name": "metadata", "email": "metadata", "year": "metadata"}[tag]
            loc = ({"row": table_row, "column": table_col,
                    **{k: int(el.attrib[k]) for k in ("colspan", "rowspan") if el.attrib.get(k, "").isdigit()}}
                   if tag in {"td", "th"} else None)
            if tag == "p" and any(xtag(child) in {"disp-formula", "fig", "table-wrap", "list", "boxed-text"} for child in el):
                note = {"where": path, "reason": "Mixed paragraph has embedded blocks; inspect the preserved paragraph structure and add manual blocks if required."}
                if note not in notes:
                    notes.append(note)
            add(el, path, owner, sections, kind, loc)
            return
        child_count = Counter()
        column = 0
        for child in el:
            child_name = xtag(child)
            child_count[child_name] += 1
            if child_name in {"td", "th"}:
                column += 1
            walk(child, f"{path}/{child_name}[{child_count[child_name]}]", owner, sections, mode,
                 child_count["tr"] if child_name == "tr" else table_row, column if child_name in {"td", "th"} else None)

    walk(root, "/article[1]")
    return rows, notes


def canonical(path):
    data = load(path)
    if isinstance(data, list):
        raise ValueError("Canonical JSON must be an object with sources and ordered blocks")
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources or any(not isinstance(s, dict) for s in sources):
        raise ValueError("Canonical JSON needs a nonempty sources array")
    ids = [s.get("source_id") for s in sources]
    if len(set(ids)) != len(ids) or any(not isinstance(i, str) or not i.strip() for i in ids):
        raise ValueError("Source IDs must be unique and nonempty")
    notes = data.get("warnings", [])
    if not isinstance(notes, list):
        raise ValueError("warnings must be an array")
    return data.get("blocks"), sources, notes


def pdf_blocks(path, source_id, executable):
    rows, notes = [], []
    with tempfile.TemporaryDirectory() as scratch:
        layout = Path(scratch) / "blocks.xml"
        try:
            run = subprocess.run([executable, "-enc", "UTF-8", "-bbox-layout", str(path.resolve()), str(layout)],
                                 capture_output=True, timeout=120)
        except FileNotFoundError:
            if executable != "pdftotext":
                raise
            return pymupdf_blocks(path, source_id)
        if run.returncode or not layout.exists():
            raise ValueError("pdftotext failed: " + run.stderr.decode("utf-8", errors="replace")[:1000])
        root = ET.fromstring(layout.read_bytes())
    for pn, page in enumerate((el for el in root.iter() if xtag(el) == "page"), 1):
        before = len(rows)
        for fn, flow in enumerate((el for el in page if xtag(el) == "flow"), 1):
            for bn, block in enumerate((el for el in flow if xtag(el) == "block"), 1):
                lines = [" ".join("".join(w.itertext()) for w in el if xtag(w) == "word")
                         for el in block if xtag(el) == "line"]
                raw = "\n".join(x for x in lines if x.strip())
                if raw:
                    loc = {"source_id": source_id, "page": pn, "flow": fn, "block": bn,
                           "bbox_pt": [float(block.get(k)) for k in ("xMin", "yMin", "xMax", "yMax")]}
                    kind = "caption" if CAPTION.match(raw) else "body"
                    rows.append({"kind": kind, "text": raw, "section": "", "location": loc})
        if before == len(rows):
            notes.append({"where": f"PDF page {pn}", "code": "empty-pdf-text-layer", "blocking": True,
                          "reason": "No text recovered by pdftotext; render and OCR if needed; never infer missing content."})
    notes.append({"where": "PDF text layer", "code": "pdf-layout-review", "blocking": True,
                  "reason": "Auto order and block bounds are provisional. Compare rendered pages, classify captions/tables/formulas and headings, remove furniture, merge/split where needed, and replace with checked canonical JSON."})
    return rows, notes


def pymupdf_blocks(path, source_id):
    try:
        import pymupdf
    except ImportError:
        raise ValueError("PDF route requires pdftotext or optional PyMuPDF; use checked canonical JSON from available extraction tools.") from None
    rows, notes = [], []
    with pymupdf.open(path) as pdf:
        for page in pdf:
            pn = page.number + 1
            before = len(rows)
            for x0, y0, x1, y1, raw, bn, kind in page.get_text("blocks", sort=False):
                if kind == 0 and raw.strip():
                    loc = {"source_id": source_id, "page": pn, "block": bn+1, "bbox_pt": [x0, y0, x1, y1]}
                    rows.append({"kind": "caption" if CAPTION.match(raw.strip()) else "body", "text": raw.strip(),
                                 "section": "", "location": loc})
            if before == len(rows):
                notes.append({"where": f"PDF page {pn}", "code": "empty-pdf-text-layer", "blocking": True,
                              "reason": "No text recovered by PyMuPDF; render and OCR if needed; never infer missing content."})
    notes.append({"where": "PDF text layer", "code": "pdf-layout-review", "blocking": True,
                  "reason": "PyMuPDF fallback preserves native object order. Compare rendered pages to establish logical reading order; classify, merge or split with checked canonical JSON."})
    return rows, notes


def normalize(path, manual, pdftotext="pdftotext"):
    path = Path(path)
    if manual or path.suffix.lower() == ".json":
        rows, sources, notes = canonical(path)
    else:
        data = path.read_bytes()
        sources = [{"source_id": "src1", "file": str(path), "sha256": sha(data)}]
        if path.suffix.lower() == ".pdf":
            rows, notes = pdf_blocks(path, "src1", pdftotext)
        elif path.suffix.lower() in {".xml", ".nxml", ".jats"}:
            rows, notes = xml_blocks(data.decode("utf-8-sig"), "src1")
        elif path.suffix.lower() in {".md", ".txt", ".text", ".markdown"}:
            rows, notes = text_blocks(data.decode("utf-8-sig"), "src1")
        else:
            raise ValueError("Use publisher XML or checked canonical JSON for DOCX/OCR. Plain input supports .md/.txt")
    if not isinstance(rows, list) or not rows:
        raise ValueError("No ordered source blocks found")
    src_ids = {s["source_id"] for s in sources}
    clean = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Invalid block {i}")
        txt, kind, location = row.get("text"), row.get("kind"), row.get("location")
        if not isinstance(txt, str) or not txt.strip() or kind not in KINDS or not isinstance(location, dict) or location.get("source_id") not in src_ids or not (set(location)-{"source_id"}):
            raise ValueError(f"Block {i} requires nonempty text, recognized kind, source_id and original location")
        if ANCHOR.search(txt):
            raise ValueError(f"Block {i} contains reserved marker syntax")
        if any(type(location.get(k)) is not int or location[k] < 1 for k in ("page", "line_start", "line_end") if k in location):
            raise ValueError(f"Block {i} invalid page/line")
        clean.append(dict(row, id=f"P{i:05d}", sha256=sha(txt)))
    return {"format": "paper-blocks/1", "sources": sources, "warnings": notes, "blocks": clean}


def glossary(path):
    entries = [] if path is None else load(path)
    if not isinstance(entries, list):
        raise ValueError("Glossary must be an array")
    occupied, ids = {}, set()
    for i, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"Glossary row {i} must be an object")
        key, src, dst, basis = (entry.get(k) for k in ("id", "source", "target", "basis"))
        if not all(isinstance(x, str) and x.strip() for x in (key, src, dst, basis)) or key in ids or ANCHOR.search(dst):
            raise ValueError(f"Glossary row {i} requires unique id and nonempty source, target, basis")
        ids.add(key)
        aliases, skip = entry.get("aliases", []), entry.get("exclude_blocks", [])
        if not isinstance(aliases, list) or any(not isinstance(a, str) or not a.strip() for a in aliases) or not isinstance(skip, list) or any(not isinstance(a, str) for a in skip):
            raise ValueError(f"Glossary row {i} has invalid aliases/exclude_blocks")
        for term in [src, *aliases]:
            folded = term.casefold()
            if folded in occupied and occupied[folded] != key:
                raise ValueError(f"Glossary variants conflict for {term!r}")
            occupied[folded] = key
    return entries


def prefix_match(term):
    return ((r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", term[0]) else "")
            + re.escape(term) + (r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", term[-1]) else ""))


def nonoverlap(items):
    # select priority, then longest, then source order; preserve actual left-to-right output
    selected = []
    for obj in sorted(items, key=lambda o: (o["priority"], o["start"], o["start"]-o["end"])):
        if not any(obj["start"] < o["end"] and obj["end"] > o["start"] for o in selected):
            selected.append(obj)
    return sorted(selected, key=lambda o: o["start"])


def translated_xref(label, target):
    match = re.fullmatch(r"("+XREF_LABEL+r")\s+("+XREF_NUM+r")", label, re.I)
    if match is None or not target.lower().startswith(("zh", "中文", "简体", "chinese", "simplified chinese")):
        return label
    word, number = match[1].lower(), match[2]
    prefix = ""
    for original, replacement in (("extended data ", "扩展数据"), ("supplementary ", "补充")):
        if word.startswith(original):
            prefix, word = replacement, word[len(original):]
    noun = "图" if word.startswith("fig") else "表" if word.startswith("tab") else "式" if word.startswith("eq") else "节"
    return "第 " + number + " 节" if noun == "节" else prefix + noun + " " + number


def protected(row, terms, target_language):
    text = row["text"]
    out = []

    def add(start, end, kind, target=None, key=None, priority=0):
        out.append({"start": start, "end": end, "kind": kind, "source": text[start:end],
                    "target": text[start:end] if target is None else target, "glossary_id": key, "priority": priority})

    if row["kind"] == "formula":
        add(0, len(text), "formula")
        return out
    direct = row.get("protect", [])
    if not isinstance(direct, list):
        raise ValueError(f"Invalid manual protection in {row['id']}")
    for obj in direct:
        lo, hi, exact, kind = (obj.get(k) for k in ("start", "end", "text", "kind"))
        if type(lo) is not int or type(hi) is not int or not (0 <= lo < hi <= len(text)) or text[lo:hi] != exact:
            raise ValueError(f"Manual protection span in {row['id']} failed source match: {obj!r}")
        if any(lo < old["end"] and hi > old["start"] for old in out):
            raise ValueError(f"Manual protection spans overlap in {row['id']}")
        add(lo, hi, kind or "verbatim")
    for level, name in enumerate(("formula", "identifier", "citation", "xref", "subsup", "quantity"), 1):
        for match in PATTERNS[name].finditer(text):
            rendering = translated_xref(match[0], target_language) if name == "xref" else None
            add(*match.span(), name, target=rendering, priority=level)
    for entry in terms:
        if row["id"] in entry.get("exclude_blocks", []) or row["kind"] == "reference" and not entry.get("apply_in_references", False):
            continue
        for alias in [entry["source"], *entry.get("aliases", [])]:
            for match in re.finditer(prefix_match(alias), text, 0 if entry.get("case_sensitive") else re.I):
                add(*match.span(), "term", entry["target"], entry["id"], priority=10)
    for match in PATTERNS["inline_id"].finditer(text):
        add(*match.span(), "inline_id", priority=11)
    return nonoverlap(out)


def spans(row, marks):
    text = row["text"]
    manual = row.get("sentence_spans")
    if manual is not None:
        if not isinstance(manual, list) or not manual:
            raise ValueError(f"Invalid sentence_spans for {row['id']}")
        prev = 0
        for pair in manual:
            if not isinstance(pair, list) or len(pair) != 2 or any(type(x) is not int for x in pair):
                raise ValueError(f"Invalid sentence_spans for {row['id']}")
            lo, hi = pair
            if not (prev <= lo < hi <= len(text)) or text[prev:lo].strip() or not text[lo:hi].strip():
                raise ValueError(f"Sentence spans omit or overlap text in {row['id']}")
            if any(a["start"] < lo < a["end"] or a["start"] < hi < a["end"] for a in marks):
                raise ValueError(f"Sentence spans divide protected text in {row['id']}")
            prev = hi
        if text[prev:].strip():
            raise ValueError(f"Sentence spans omit tail in {row['id']}")
        return manual
    if row["kind"] in {"formula", "title", "heading", "table_head", "table_cell", "reference", "metadata"}:
        return [[0, len(text)]]
    abbr = [m.span() for m in TERM_ABBR.finditer(text)]
    ignore = abbr + [(a["start"], a["end"]) for a in marks]
    boundaries = [0]
    for m in END.finditer(text):
        start, stop = m.span()
        if any(lo <= start < hi for lo, hi in ignore):
            continue
        if m[0][0] in "!?。！？" or stop == len(text) or text[stop].isspace():
            boundaries.append(stop)
    if boundaries[-1] < len(text):
        boundaries.append(len(text))
    out = []
    for start, end in zip(boundaries, boundaries[1:]):
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end-1].isspace():
            end -= 1
        if end > start:
            out.append([start, end])
    return out


def prepare(doc, terms, target):
    valid_ids = {b["id"] for b in doc["blocks"]}
    for entry in terms:
        missing = set(entry.get("exclude_blocks", []))-valid_ids
        if missing:
            raise ValueError(f"{entry['id']} exclude_blocks not in input: {sorted(missing)}")
    blocks = []
    for block_i, b in enumerate(doc["blocks"], 1):
        marks = protected(b, terms, target)
        block_units = []
        for sent_i, (lo, hi) in enumerate(spans(b, marks), 1):
            sid = b["id"] + f".S{sent_i:03d}"
            source, masked, at = b["text"][lo:hi], [], lo
            selected = [m for m in marks if lo <= m["start"] and m["end"] <= hi]
            for idx, obj in enumerate(selected, 1):
                obj = dict(obj, token=f"[[P{block_i}:{sum(len(x['protected']) for x in block_units)+idx}]]")
                obj.pop("priority", None)
                selected[idx-1] = obj
                masked.extend([b["text"][at:obj["start"]], obj["token"]])
                at = obj["end"]
            masked.append(b["text"][at:hi])
            unit = {"id": sid, "start": lo, "end": hi, "source": source,
                    "masked": "".join(masked), "protected": selected}
            block_units.append(unit)
        blocks.append(dict(b, units=block_units))
    return dict(doc, format="paper-translation-ledger/1", blocks=blocks, glossary=terms, target_language=target,
                ledger_sha256=sha(json.dumps([target, terms, blocks], ensure_ascii=False, sort_keys=True)))


def batches(ledger, size):
    flat = [(b, u) for b in ledger["blocks"] for u in b["units"]]
    chunks, indices, n = [], [], 0
    for i, (_, u) in enumerate(flat):
        if indices and n + len(u["masked"]) > size:
            chunks.append(indices)
            indices, n = [], 0
        indices.append(i)
        n += len(u["masked"])
    if indices:
        chunks.append(indices)
    for j, chunk in enumerate(chunks, 1):
        left, right = chunk[0]-1, chunk[-1]+1
        result = []
        for k in chunk:
            b, u = flat[k]
            result.append({**u, "kind": b["kind"], "location": b["location"], "section": b.get("section", "")})
        context = {key: {"id": flat[k][1]["id"], "source": flat[k][1]["source"], "location": flat[k][0]["location"]}
                   for key, k in (("previous", left), ("next", right)) if 0 <= k < len(flat)}
        yield {"batch": j, "target_language": ledger["target_language"], "context_only": context, "units": result,
               "ledger_sha256": ledger["ledger_sha256"]}


def nonempty(obj):
    return isinstance(obj, str) and bool(obj.strip())


def load_draft(paths, ledger):
    proposals, trouble, unknown = {}, [], []
    valid = {u["id"] for b in ledger["blocks"] for u in b["units"]}
    for path in paths:
        data = load(path)
        if not isinstance(data, dict) or not isinstance(data.get("units"), list):
            trouble.append({"where": str(path), "reason": "Invalid draft document", "code": "invalid-draft"})
            continue
        if data.get("ledger_sha256") != ledger["ledger_sha256"]:
            trouble.append({"where": str(path), "reason": "Draft belongs to a different document/glossary/target version", "code": "draft-ledger-mismatch"})
            continue
        for item in data["units"]:
            key = item.get("id") if isinstance(item, dict) else None
            if not isinstance(key, str) or key not in valid:
                unknown.append(str(key))
            elif key in proposals:
                proposals[key] = None
            else:
                proposals[key] = item
    if unknown:
        trouble.append({"where": "draft units", "reason": "Unknown sentence IDs: " + ", ".join(sorted(set(unknown))), "code": "unknown-units"})
    return proposals, trouble


def rejoin(units, target):
    if any(u["translation"] is None for u in units):
        return None
    if not units:
        return None
    # JSON keeps individual sentence boundaries for all languages.
    glue = "" if target.lower().startswith(("zh", "ja", "中文", "简体", "日语", "chinese", "japanese", "simplified chinese")) else " "
    return glue.join(u["translation"].strip() for u in units)


def evaluate(ledger, proposals):
    blocks, issues = [], []
    occurred, delivered, counts = Counter(), Counter(), Counter()
    for b in ledger["blocks"]:
        units = []
        for u in b["units"]:
            key = u["id"]
            draft = proposals.get(key)
            marks = {m["token"]: m for m in u["protected"]}
            occurred.update(m["glossary_id"] for m in marks.values() if m["glossary_id"])
            occurrence = [dict(x) for x in marks.values()]
            good, basis, checks, human = None, None, {}, None
            code, error = None, None
            if draft is None:
                code, error = ("duplicate-unit", "Sentence appears in multiple draft entries") if key in proposals else ("missing-unit", "Sentence has no draft")
            else:
                masked = draft.get("target_masked")
                basis = draft.get("basis")
                checks = draft.get("checks")
                human = draft.get("uncertainty")
                plain = ANCHOR.sub("", masked) if nonempty(masked) else ""
                mode = draft.get("mode", "translate")
                proper = re.search(r"[A-Za-z\u3400-\u9fff\u3040-\u30ff]", ANCHOR.sub("", u["masked"]))
                if not nonempty(masked):
                    code, error = "no-target", human if nonempty(human) else "No usable target text"
                elif Counter(ANCHOR.findall(masked)) != Counter(marks.keys()):
                    code, error = "protected-token-mismatch", "Missing, duplicate or foreign protected marker"
                elif "[[P" in plain or "�" in plain:
                    code, error = "malformed-output", "Malformed marker or invalid character in target"
                elif any(re.search(r"\d", rest) or any(PATTERNS[name].search(rest) for name in ("formula", "citation", "identifier", "subsup"))
                         for rest in ANCHOR.split(masked)):
                    code, error = "unexpected-target-fact-token", "New or changed unprotected number, formula, citation or identifier; use ledger tokens"
                if not code and (mode not in {"translate", "preserve"} or (mode == "preserve" and masked != u["masked"])):
                    code, error = "invalid-preservation", "Preserve mode must copy the masked source literally"
                if not code and mode == "translate" and masked.strip() == u["masked"].strip() and proper:
                    code, error = "untranslated-prose", "Draft copies translatable source prose; translate it or document supported verbatim preservation"
                if not code and mode == "preserve" and b["kind"] not in {"reference", "formula", "metadata", "table_cell", "other"} and proper and draft.get("already_target_language") is not True:
                    code, error = "untranslated-prose", "Preservation of prose requires explicit already_target_language and review"
                if not code and (not nonempty(basis) or not isinstance(checks, dict) or set(checks) != set(FIELDS)
                                 or any(checks[k] not in {"kept", "na", "unresolved"} for k in FIELDS)):
                    code, error = "review-record-missing", "Need a sentence-specific translation basis and all five semantic check dispositions"
                if not code and "unresolved" in checks.values() and not nonempty(human):
                    code, error = "uncertainty-explanation-missing", "A semantic uncertainty requires an explanation"
                if not code and "unresolved" in checks.values():
                    code, error = "semantic-unresolved", human
                if not code:
                    good = ANCHOR.sub(lambda match: marks[match[0]]["target"], masked).strip()
                    for m in occurrence:
                        m["retained"] = True
                    delivered.update(m["glossary_id"] for m in marks.values() if m["glossary_id"])
                    counts["verbatim" if mode == "preserve" else "translated"] += 1
                    if nonempty(human):
                        issues.append({"where": key, "location": b["location"], "reason": human, "code": "review-needed"})
            if code:
                counts[code] += 1
                issues.append({"where": key, "location": b["location"], "reason": error, "code": code})
            units.append({"sentence_id": key, "source_span": [u["start"], u["end"]], "source_text": u["source"],
                          "translation": good, "translation_basis": basis, "semantic_review": checks if isinstance(checks, dict) else {},
                          "status": "unresolved" if code else "needs_review" if nonempty(human) else "verified_structure",
                          "protected": occurrence})
        complete = all(u["translation"] is not None for u in units)
        blocks.append({"paragraph_id": b["id"], "kind": b["kind"], "section": b.get("section", ""), "location": b["location"],
                       "source_text": b["text"], "source_sha256": b["sha256"],
                       "translation": rejoin(units, ledger["target_language"]) if complete else None, "sentences": units,
                       "status": "incomplete" if not complete else "needs_review" if any(u["status"] == "needs_review" for u in units) else "complete"})
    terms = [dict(t, occurrences=occurred[t["id"]], inserted=delivered[t["id"]]) for t in ledger["glossary"]]
    return blocks, terms, issues, dict(counts)


def contract_fields(contract):
    if contract is None:
        return {}
    if isinstance(contract, list):
        fields = {}
        for spec in contract:
            key = spec if isinstance(spec, str) else (spec.get("name") or spec.get("field") or spec.get("key")) if isinstance(spec, dict) else None
            if not nonempty(key) or key in fields:
                raise ValueError("output_contract list needs unique string fields or named specifications")
            fields[key] = spec if isinstance(spec, dict) else None
        return fields
    if isinstance(contract, dict):
        for wrapper in ("properties", "fields", "required_fields", "schema", "result_json", "result.json"):
            if wrapper in contract and isinstance(contract[wrapper], (list, dict)):
                return contract_fields(contract[wrapper])
        if isinstance(contract.get("required"), list):
            return contract_fields(contract["required"])
        return contract
    raise ValueError("Unrecognized output_contract; inspect case.json and map the required field names")


def flatten_key(name):
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def apply_contract(result, case, explicit):
    fields = contract_fields(case.get("output_contract"))
    if not isinstance(explicit, dict):
        raise ValueError("--contract-values needs a JSON object")
    if set(explicit)-set(fields):
        raise ValueError("--contract-values has fields absent from output_contract")
    if set(explicit) & {"case_id", "status", "sources", "uncertainty", "change_log", "quality_checks"}:
        raise ValueError("Do not override computed provenance/status/QA fields")
    if "case_id" in case:
        result["case_id"] = case["case_id"]
    if result.get("case_id") in (None, ""):
        raise ValueError("case.json has no case_id")
    aliases = {}
    for key, value in result.items():
        aliases[flatten_key(key)] = value
    groups = {
        "bilingual_segments": ("translations", "parallel_text", "translation_segments", "aligned_paragraphs", "paragraph_alignment", "bilingual_paragraphs", "paragraphs", "segments", "section_translations", "aligned_segments"),
        "glossary": ("terminology", "terms", "term_glossary", "terminology_table", "glossary_entries"),
        "sources": ("evidence", "source_locations", "provenance", "source_references", "evidence_locations"),
        "uncertainty": ("uncertainties", "limitations", "unresolved", "issues", "uncertain_items", "manual_review"),
        "change_log": ("changes", "changelog", "change_records", "decision_log", "edits"),
        "quality_checks": ("validation", "qa", "qc", "checks", "quality_report", "validation_report"),
        "status": ("run_status", "result_status", "execution_status"),
        "artifacts": ("output_files", "deliverables", "files"),
        "result": ("main_result", "translation", "bilingual_result", "bilingual_translation"),
    }
    for source, names in groups.items():
        for alt in names:
            aliases[flatten_key(alt)] = result[source]
    missing = []
    for name, spec in fields.items():
        key = flatten_key(name)
        if name in explicit:
            result[name] = explicit[name]
        elif name not in result and key in aliases:
            want = spec.get("type") if isinstance(spec, dict) else spec if spec in ("array", "object", "string", "boolean", "integer", "number") else None
            proposed = aliases[key]
            kinds = {"array": list, "object": dict, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
            if not isinstance(want, str) or want not in kinds or isinstance(proposed, kinds[want]):
                result[name] = proposed
        if name not in result:
            result[name] = None
            missing.append(name)
    if missing:
        result["uncertainty"].append({"code": "unfilled-contract-fields", "where": "output_contract", "reason": "Map these fields explicitly using actual output: " + ", ".join(missing)})
        if result["status"] == "success":
            result["status"] = "partial"
    status_spec = fields.get("status")
    if isinstance(status_spec, dict) and isinstance(status_spec.get("enum"), list):
        equivalents = {"success": ("success", "completed", "complete", "ok", "成功"),
                       "partial": ("partial", "partial_success", "partial_complete", "部分完成"),
                       "unable_to_determine": ("unable_to_determine", "cannot_determine", "insufficient_evidence", "blocked", "failed", "error", "无法判断")}
        status = result["status"]
        candidate = next((x for x in equivalents[status] if x in status_spec["enum"]), None)
        if candidate:
            result["status"] = candidate
    for name in fields:
        if flatten_key(name) in {"runstatus", "resultstatus", "executionstatus"} and name not in explicit:
            result[name] = result["status"]
    return missing


def human_md(result):
    out = ["# 文献双语对照", "", f"目标语言：{escape(str(result.get('target_language', '')))}；状态：`{result['status']}`。", ""]
    for p in result["bilingual_segments"]:
        loc = ", ".join(f"{k}={v}" for k, v in p["location"].items())
        out += [f"## {p['paragraph_id']} · {escape(p['kind'])}", f"{escape(p['section'])}；位置：{escape(loc)}", ""]
        for s in p["sentences"]:
            out += [f"**{s['sentence_id']} 原文**：<span>{escape(s['source_text']).replace(chr(10), '<br>')}</span>", "",
                    f"**译文**：<span>{escape(s['translation'] or '〔未译/待复核；见 quality_checks.json〕').replace(chr(10), '<br>')}</span>", ""]
    return "\n".join(out) + "\n"


def export(result, out):
    out.mkdir(parents=True, exist_ok=True)
    save(out / "result.json", result)
    save(out / "glossary.json", result["glossary"])
    save(out / "quality_checks.json", {"checks": result["quality_checks"], "uncertainty": result["uncertainty"], "status": result["status"]})
    (out / "bilingual.md").write_text(human_md(result), encoding="utf-8", newline="\n")


def make_result(case, explicit, target, blocks, terms, sources, issues, changes, counts):
    total = sum(len(b["sentences"]) for b in blocks)
    done = sum(s["translation"] is not None for b in blocks for s in b["sentences"])
    whole = sum(b["translation"] is not None for b in blocks)
    quality = {"paragraphs_delivered": whole, "paragraphs_indexed": len(blocks), "sentences_delivered": done,
               "sentences_indexed": total, "counts": counts,
               "locked_occurrences": sum(t["occurrences"] for t in terms), "locked_inserted": sum(t["inserted"] for t in terms),
               "semantic_review_method": "Agent recorded; no automated guarantee of meaning"}
    artifacts = ["bilingual.md", "glossary.json", "quality_checks.json"]
    blocking = [i for i in issues if not isinstance(i, dict) or i.get("blocking", True)]
    result = {"case_id": case.get("case_id", case.get("id")), "target_language": target,
              "status": "unable_to_determine" if not done else "partial" if blocking or done != total else "success",
              "sources": sources, "uncertainty": issues, "change_log": changes, "artifacts": artifacts,
              "bilingual_segments": blocks, "glossary": terms, "quality_checks": quality,
              "result": {"bilingual_segments": blocks, "glossary": terms, "artifacts": artifacts}}
    # Keep full detail once in JSON unless the contract explicitly asks for its own result object.
    if "result" not in contract_fields(case.get("output_contract")):
        result["result"] = {"bilingual_file": "bilingual.md", "paragraph_count": len(blocks), "glossary_file": "glossary.json"}
    missing = apply_contract(result, case, explicit)
    return result, missing


def build_cli():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version=VERSION)
    subs = cli.add_subparsers(dest="command", required=True)
    norm = subs.add_parser("normalize")
    norm.add_argument("source", type=Path)
    norm.add_argument("--out", required=True, type=Path)
    norm.add_argument("--canonical", action="store_true")
    norm.add_argument("--pdftotext", default="pdftotext")
    prep = subs.add_parser("prepare")
    prep.add_argument("normalized", type=Path)
    prep.add_argument("--out", required=True, type=Path)
    prep.add_argument("--glossary", type=Path)
    prep.add_argument("--target", default="zh-CN")
    prep.add_argument("--batch-dir", type=Path)
    prep.add_argument("--batch-chars", type=int, default=1800)
    finish = subs.add_parser("finish")
    finish.add_argument("ledger", type=Path)
    finish.add_argument("--draft", type=Path, action="append", default=[])
    finish.add_argument("--draft-dir", type=Path)
    blocked = subs.add_parser("blocked")
    blocked.add_argument("--reason", required=True)
    blocked.add_argument("--where", required=True)
    blocked.add_argument("--sources", type=Path)
    blocked.add_argument("--target", default="zh-CN")
    for sub in (finish, blocked):
        sub.add_argument("--case", type=Path, required=True)
        sub.add_argument("--out", type=Path, required=True)
        sub.add_argument("--contract-values", type=Path)
        sub.add_argument("--strict", action="store_true")
    return cli


def main():
    args = build_cli().parse_args()
    if args.command == "normalize":
        doc = normalize(args.source, args.canonical, args.pdftotext)
        save(args.out, doc)
        print(f"normalized={len(doc['blocks'])} warnings={len(doc['warnings'])}")
        return 0
    if args.command == "prepare":
        doc = load(args.normalized)
        if doc.get("format") != "paper-blocks/1" or args.batch_chars < 100:
            raise ValueError("Use normalized document and batch size of at least 100 characters")
        ledger = prepare(doc, glossary(args.glossary), args.target)
        save(args.out, ledger)
        if args.batch_dir is not None:
            args.batch_dir.mkdir(parents=True, exist_ok=True)
            if any(args.batch_dir.glob("batch-*.json")):
                raise ValueError("Use a fresh batch directory after changing source/glossary")
            batch_count = 0
            for batch in batches(ledger, args.batch_chars):
                batch_count += 1
                save(args.batch_dir / f"batch-{batch['batch']:03d}.json", batch)
        else:
            batch_count = 0
        print(f"ledger_sha256={ledger['ledger_sha256']} blocks={len(ledger['blocks'])} batches={batch_count}")
        return 0
    case = load(args.case)
    if not isinstance(case, dict):
        raise ValueError("case.json must be an object")
    explicit = load(args.contract_values) if args.contract_values else {}
    if args.command == "finish":
        ledger = load(args.ledger)
        if ledger.get("format") != "paper-translation-ledger/1" or not isinstance(ledger.get("ledger_sha256"), str):
            raise ValueError("Use the generated ledger")
        current_hash = sha(json.dumps([ledger["target_language"], ledger["glossary"], ledger["blocks"]], ensure_ascii=False, sort_keys=True))
        if current_hash != ledger["ledger_sha256"]:
            raise ValueError("Ledger changed outside prepare")
        paths = [*args.draft, *(sorted(args.draft_dir.glob("*.json")) if args.draft_dir else [])]
        proposals, errors = load_draft(paths, ledger)
        blocks, terms, issues, counts = evaluate(ledger, proposals)
        result, missing = make_result(case, explicit, ledger["target_language"], blocks, terms, ledger["sources"],
                                      [*ledger["warnings"], *errors, *issues],
                                      [{"action": "indexed source and locked source spans", "ledger_sha256": ledger["ledger_sha256"], "tool_version": VERSION},
                                       {"action": "validated sentence identities and reconstructed protected text", "draft_sha256": [sha(p.read_bytes()) for p in paths], "counts": counts}], counts)
    else:
        result, missing = make_result(case, explicit, args.target, [], [], load(args.sources) if args.sources else [],
                                      [{"code": "source-blocked", "where": args.where, "reason": args.reason}],
                                      [{"action": "recorded an input or extraction blocker", "tool_version": VERSION}], {})
    export(result, args.out)
    print(json.dumps({"status": result["status"], "missing_contract_fields": missing, **result["quality_checks"]}, ensure_ascii=True))
    return 2 if args.strict and (missing or result["quality_checks"]["sentences_indexed"] == 0
                                 or any(not isinstance(i, dict) or i.get("blocking", True) for i in result["uncertainty"])) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TypeError, AttributeError, KeyError, OSError, ET.ParseError, subprocess.TimeoutExpired) as err:
        print(f"paper-translation: {err}", file=sys.stderr)
        sys.exit(2)
