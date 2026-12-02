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

VERSION = "1.1.0"
FORMAT = {
    ".pdf": "pdf", ".docx": "docx", ".md": "markdown", ".markdown": "markdown",
    ".txt": "text", ".rst": "text", ".csv": "csv", ".tsv": "tsv", ".json": "json",
    ".jats": "jats", ".nxml": "jats", ".xml": "jats",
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


def section(manifest, source_id, identifier, heading, level, parents=(), inferred=False):
    result = {"id": f"{source_id}-sec-{identifier}", "source_id": source_id,
              "heading": heading, "level": level, "order": len(manifest["sections"]) + 1}
    if parents:
        result["parent_id"] = parents[-1]["id"]
    if inferred:
        result["inferred"] = True
    manifest["sections"].append(result)
    return result


def attach_section(row, parents):
    if parents:
        row["section_id"] = parents[-1]["id"]
    for parent in parents:
        if "start_anchor_id" not in parent:
            parent.update(start_anchor_id=row["id"], start_locator=row["locator"])
    return row


def text_records(path, source_id, markdown, manifest):
    lines = read_utf8(path).splitlines()
    buffered, stack = [], []
    start = 0
    fence = None
    heading_pattern = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
    fence_pattern = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)$")
    setext_pattern = re.compile(r"^ {0,3}(=+|-+)\s*$")

    def entry(first, last, value, kind):
        row = text_anchor(source_id, first, {"line_start": first, "line_end": last},
                          value, kind, [(s["level"], s["heading"]) for s in stack])
        return attach_section(row, stack)

    def heading(first, last, value, title, level):
        stack[:] = [record for record in stack if record["level"] < level]
        stack.append(section(manifest, source_id, f"l{first:04d}", title, level, stack))
        return entry(first, last, value, "heading")

    def block(first, last, buf):
        value = "\n".join(buf)
        label = re.sub(r"^[*_]{1,3}", "", value.lstrip())
        return entry(first, last, value, "caption_candidate" if markdown and CAPTION.match(label) else "paragraph")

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
        underlined = setext_pattern.match(line) if markdown and fence is None and buffered else None
        if (underlined and all(not fence_pattern.match(previous) for previous in buffered)
                and not any(previous.lstrip().startswith(("-", "* ", "+ ", "|", ">")) for previous in buffered)):
            title = " ".join(previous.strip() for previous in buffered)
            raw_heading = "\n".join([*buffered, line])
            yield heading(start, number, raw_heading, title, 1 if underlined[1].startswith("=") else 2)
            buffered = []
            continue
        if match or (not line.strip() and fence is None):
            if buffered:
                yield block(start, number - 1, buffered)
                buffered = []
            if match:
                level = len(match[1])
                title = re.sub(r"[ \t]+#+[ \t]*$", "", match[2]).strip()
                yield heading(number, number, line, title, level)
        else:
            if not buffered:
                start = number
            buffered.append(line)
    if buffered:
        yield block(start, len(lines), buffered)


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
                    depth = int(level) + 1
                    stack[:] = [record for record in stack if record["level"] < depth]
                    stack.append(section(manifest, source_id, f"d{paragraph_number:04d}", value.strip(), depth, stack))
                    kind = "heading"
                locator = {"part": part, "paragraph": paragraph_number}
                row = text_anchor(source_id, block_number, locator, value, kind,
                                  [(s["level"], s["heading"]) for s in stack])
                yield attach_section(row, stack)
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
                        item = text_anchor(source_id, block_number, locator, value, "table_row",
                                           [(s["level"], s["heading"]) for s in stack])
                        yield attach_section(item, stack)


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


JATS_SECTION_TAGS = {"abstract", "trans-abstract", "sec", "app", "boxed-text", "ref-list", "ack", "glossary", "sub-article"}
JATS_NESTED_BLOCKS = {"fig", "fig-group", "table-wrap", "table-wrap-group", "disp-formula",
                      "disp-formula-group", "disp-quote", "list", "boxed-text", "supplementary-material",
                      "def-list", "sec"}
JATS_LINE_BLOCKS = {"p": "paragraph", "title": "title", "article-title": "article_title",
                    "subtitle": "subtitle", "kwd": "keyword", "fn": "footnote",
                    "ref": "reference", "list-item": "list_item", "term": "term",
                    "def": "definition", "code": "code", "statement": "statement"}
JATS_IMAGE_TAGS = {"graphic", "media", "inline-graphic"}
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
XML_DECLARATION = re.compile(r"""<!\s*DOCTYPE\b(?:\"[^\"]*\"|'[^']*'|[^'\"<>\[\]])*>""", re.I)
XML_UNSUPPORTED = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)


def xml_name(node):
    return node.tag.rsplit("}", 1)[-1]


def xml_id(node):
    return node.get("id") or node.get(XML_ID)


def xml_children(node, path):
    counts = {}
    for child in node:
        name = xml_name(child)
        counts[name] = counts.get(name, 0) + 1
        yield name, child, f"{path}/{name}[{counts[name]}]"


def xml_path_locator(node, path, **extra):
    result = {"xml_path": path, **extra}
    identifier = xml_id(node)
    if identifier:
        result["jats_id"] = identifier
    return result


def xml_collapsed(values):
    return re.sub(r"\s+", " ", "".join(values)).strip()


def load_jats_xml(path, manifest):
    """Strip normal publisher DTD references without opening them or expanding entities."""
    raw = path.read_bytes()
    if raw.startswith((b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")):
        codec = "utf-32"
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        codec = "utf-16"
    elif raw.startswith(b"\x00\x00\x00<"):
        codec = "utf-32-be"
    elif raw.startswith(b"<\x00\x00\x00"):
        codec = "utf-32-le"
    elif raw.startswith(b"\x00<\x00"):
        codec = "utf-16-be"
    elif raw.startswith(b"<\x00"):
        codec = "utf-16-le"
    else:
        codec = "latin-1"  # reversible envelope; ElementTree decodes according to the original declaration
    envelope = raw.decode(codec)
    # Treat comments and CDATA as opaque: their content may include a literal DOCTYPE.
    pattern = re.compile(r"<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|" + XML_DECLARATION.pattern, re.I)
    removed = []
    def clean(match):
        value = match.group()
        if value.startswith(("<!--", "<![CDATA[")):
            return value
        removed.append(value)
        return ""
    envelope = pattern.sub(clean, envelope)
    checked = re.sub(r"<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>", "", envelope)
    if XML_UNSUPPORTED.search(checked) or len(removed) > 1:
        raise ExtractionError("unsupported_jats_dtd", "Internal DTD subsets and entity declarations are not expanded.")
    if removed:
        add_warning(manifest, "external_jats_dtd_ignored",
                    "Publisher DTD reference was removed; no DTD resources were resolved.")
    try:
        # A decoded Unicode string also works for wide encodings unsupported by Expat.
        return ET.fromstring(envelope.encode("latin-1") if codec == "latin-1" else envelope)
    except ET.ParseError as error:
        raise ExtractionError("jats_parse_failed", str(error)[:240]) from error


def formula_value(node):
    if xml_name(node) == "tex-math":
        return (node.text or "").strip()
    options = [subnode for subnode in node.iter() if xml_name(subnode) == "tex-math" and (subnode.text or "").strip()]
    if options:
        return options[0].text.strip()
    math = next((subnode for subnode in node.iter() if xml_name(subnode) == "math"), None)
    if math is not None:
        # A linear reading aid, not a mathematically canonical string; layout still requires source markup.
        def math_value(value):
            name = xml_name(value)
            if name in {"annotation", "annotation-xml"}:
                return ""
            body = [content for child in value if (content := math_value(child))]
            own = (value.text or "").strip()
            if name == "msub" and len(body) == 2:
                return f"{body[0]}_({body[1]})"
            if name == "msup" and len(body) == 2:
                return f"{body[0]}^({body[1]})"
            if name == "msubsup" and len(body) == 3:
                return f"{body[0]}_({body[1]})^({body[2]})"
            if name == "mfrac" and len(body) == 2:
                return f"({body[0]})/({body[1]})"
            return own + "".join(body)
        return math_value(math)
    return xml_collapsed(node.itertext())


def jats_inline(node):
    name = xml_name(node)
    if name == "break":
        return " "
    if name in {"inline-formula", "disp-formula"}:
        return formula_value(node)
    if name in JATS_IMAGE_TAGS or name in {"label", "alt-text", "long-desc"}:
        return ""
    if name == "alternatives":
        candidate = next((child for child in node if xml_name(child) in {"tex-math", "math", "textual-form"}), None)
        return formula_value(candidate) if candidate is not None else ""
    pieces = [node.text or ""]
    for child in node:
        pieces.extend((jats_inline(child), child.tail or ""))
    value = "".join(pieces)
    return f"_({value})" if name == "sub" else f"^({value})" if name == "sup" else value


def jats_records(path, source_id, manifest):
    root = load_jats_xml(path, manifest)
    root_name = xml_name(root)
    root_path = f"/{root_name}[1]"
    if root_name not in {"article", "sub-article"}:
        articles = [(sub, subpath) for tag, sub, subpath in xml_children(root, root_path) if tag == "article"]
        if root_name not in {"article-set", "pmc-articleset", "articles"} or len(articles) != 1:
            raise ExtractionError("not_single_jats_article",
                                  "Require one JATS article (or a wrapper containing exactly one); select separate originals for multiple articles.")
        root, root_path = articles[0]

    emitted = 0
    sections = 0
    visual_assets = []
    for container_tag, front, frontpath in xml_children(root, root_path):
        if container_tag == "front":
            for tag, article_meta, metapath in xml_children(front, frontpath):
                if tag == "article-meta":
                    refs = []
                    for meta_tag, child, childpath in xml_children(article_meta, metapath):
                        if meta_tag in {"article-id", "article-version"} and (value := xml_collapsed(child.itertext())):
                            refs.append({"value": value, "type": child.get("pub-id-type") or meta_tag,
                                         "locator": xml_path_locator(child, childpath)})
                    if refs:
                        manifest["bibliographic_identifiers"] = refs

    def new_section(node, nodepath, heading, parents, inferred=False):
        nonlocal sections
        sections += 1
        s = section(manifest, source_id, f"x{sections:04d}", heading, len(parents) + 1, parents, inferred=inferred)
        s["section_locator"] = xml_path_locator(node, nodepath)
        return s

    def emit(node, nodepath, value, kind, parents, **loc):
        nonlocal emitted
        if not value.strip():
            return None
        emitted += 1
        row = anchor(source_id, f"x{emitted:05d}", xml_path_locator(node, nodepath, **loc), value,
                     kind, [record["heading"] for record in parents])
        return attach_section(row, parents)

    def pieces(node, nodepath):
        yield node.text or ""
        for tag, child, childpath in xml_children(node, nodepath):
            if tag in JATS_NESTED_BLOCKS:
                yield child, childpath
            elif tag not in JATS_IMAGE_TAGS:
                wrapped = any(xml_name(part) in JATS_NESTED_BLOCKS for part in child.iter())
                has_boundary = tag in {"p", "title", "list-item"}
                if has_boundary:
                    yield " "
                if wrapped:
                    yield from pieces(child, childpath)
                else:
                    yield jats_inline(child)
                if has_boundary:
                    yield " "
            if tag in JATS_IMAGE_TAGS:
                visual_assets.append(xml_path_locator(child, childpath, href=child.get(XLINK_HREF) or child.get("href")))
            if child.tail:
                yield child.tail

    def text_and_nested(node, nodepath, kind, parents, **loc):
        material = list(pieces(node, nodepath))
        divided = any(isinstance(piece, tuple) for piece in material)
        buffer = []
        part = 1
        for piece in [*material, (None, "")]:
            if isinstance(piece, str):
                buffer.append(piece)
                continue
            value = xml_collapsed(buffer)
            if value:
                local = {**loc, "text_part": part} if divided else loc
                row = emit(node, nodepath, value, kind, parents, **local)
                if row:
                    yield row
                part += 1
            buffer = []
            if piece[0] is not None:
                yield from visit(piece[0], piece[1], parents)

    def table_records(node, nodepath, parents, label):
        def row_nodes(parent, parentpath, group=None):
            for tag, child, childpath in xml_children(parent, parentpath):
                if tag == "tr":
                    yield child, childpath, group
                elif tag in {"thead", "tbody", "tfoot"}:
                    yield from row_nodes(child, childpath, tag)
        occupied = {}
        rows = list(row_nodes(node, nodepath))
        if not rows:
            add_warning(manifest, "jats_table_layout_requires_review",
                        "No HTML-style text rows were available; inspect other table representations.",
                        xml_path=nodepath)
            manifest["_incomplete"] = True
        for rn, (row, rowpath, group) in enumerate(rows, 1):
            cn = 1
            for tag, cell, cellpath in xml_children(row, rowpath):
                if tag not in {"th", "td"}:
                    continue
                while occupied.get(cn, 0) >= rn:
                    cn += 1
                def span(name):
                    raw = cell.get(name, "1")
                    return int(raw) if re.fullmatch(r"[1-9][0-9]{0,3}", raw) else 1
                rowspan, colspan = span("rowspan"), span("colspan")
                loc = {"row": rn, "column": cn}
                if label:
                    loc["label"] = label
                if group:
                    loc["row_group"] = group
                if rowspan > 1:
                    loc["rowspan"] = rowspan
                    for col in range(cn, cn + colspan):
                        occupied[col] = rn + rowspan - 1
                if colspan > 1:
                    loc["colspan"] = colspan
                for key in ("headers", "scope"):
                    if cell.get(key):
                        loc[key] = cell.get(key)
                yield from text_and_nested(cell, cellpath, "table_header" if tag == "th" or group == "thead" else "table_cell",
                                           parents, **loc)
                cn += colspan

    def display(node, nodepath, parents, tag):
        def display_text(element):
            """Preserve visible XML order, separating explicit block boundaries."""
            parts = [element.text or ""]
            for child in element:
                name = xml_name(child)
                if name in {"p", "title", "fn", "list", "list-item", "sec"}:
                    parts.extend((" ", display_text(child), " "))
                else:
                    parts.append(jats_inline(child))
                parts.append(child.tail or "")
            return "".join(parts)

        children = list(xml_children(node, nodepath))
        label_item = next(((n, p) for k, n, p in children if k == "label"), None)
        label = xml_collapsed(label_item[0].itertext()) if label_item is not None else None
        label_locator = {"label": label} if label else {}
        if tag == "disp-formula":
            if label_item is not None:
                out = emit(label_item[0], label_item[1], label, "formula_label", parents, **label_locator)
                if out:
                    yield out
            value = formula_value(node)
            if label and not any(xml_name(sub) in {"tex-math", "math"} for sub in node.iter()):
                value = xml_collapsed([node.text or "", *(
                    (jats_inline(sub) if kind != "label" else "") + (sub.tail or "") for kind, sub, _ in children
                )])
            out = emit(node, nodepath, value, "formula", parents, **label_locator)
            if out:
                yield out
            else:
                add_warning(manifest, "jats_formula_text_unavailable", xml_path=nodepath)
                manifest["_incomplete"] = True
            return
        display_kind = "table" if tag == "table-wrap" else ("figure" if tag == "fig" else "supplement")
        for kind, child, childpath in children:
            if kind == "label":
                row = emit(child, childpath, xml_collapsed(child.itertext()), f"{display_kind}_label",
                           parents, **label_locator)
                if row:
                    yield row
            elif kind in {"caption", "table-wrap-foot", "alt-text", "long-desc"}:
                value = xml_collapsed([display_text(child)])
                suffix = "caption" if kind == "caption" else ("footnote" if kind == "table-wrap-foot" else "alt_text")
                row = emit(child, childpath, value, f"{display_kind}_{suffix}", parents, **label_locator)
                if row:
                    yield row
            elif kind in {"table", "alternatives"} and tag == "table-wrap":
                table_item = (child, childpath) if kind == "table" else next(
                    ((part, ptr) for name, part, ptr in xml_children(child, childpath) if name == "table"), None)
                if table_item is not None:
                    yield from table_records(table_item[0], table_item[1], parents, label)
                elif kind == "alternatives":
                    assets = [(part, ptr) for n, part, ptr in xml_children(child, childpath) if n in JATS_IMAGE_TAGS]
                    for part, ptr in assets:
                        visual_assets.append(xml_path_locator(part, ptr, **label_locator, href=part.get(XLINK_HREF) or part.get("href")))
            else:
                if kind in JATS_IMAGE_TAGS:
                    visual_assets.append(xml_path_locator(child, childpath, **label_locator, href=child.get(XLINK_HREF) or child.get("href")))
                else:
                    yield from visit(child, childpath, parents)

    def visit(node, nodepath, parents):
        tag = xml_name(node)
        if tag in JATS_SECTION_TAGS:
            found_title = next(((child, childpath) for child_tag, child, childpath in xml_children(node, nodepath)
                                if child_tag == "title"), None)
            title = xml_collapsed([jats_inline(found_title[0])]) if found_title is not None else ""
            neutral = {"abstract": "Abstract", "trans-abstract": "Translated abstract", "app": "Appendix",
                       "ref-list": "References", "ack": "Acknowledgments", "glossary": "Glossary",
                       "boxed-text": "Boxed text", "sub-article": "Sub-article"}
            parents = [*parents, new_section(node, nodepath, title or neutral.get(tag, "Untitled section"),
                                              parents, inferred=not bool(title))]
            for child_tag, child, childpath in xml_children(node, nodepath):
                if child_tag == "title" and found_title is not None and child is found_title[0]:
                    row = emit(child, childpath, title, "heading", parents)
                    if row:
                        yield row
                elif child_tag == "label":
                    row = emit(child, childpath, xml_collapsed(child.itertext()), "section_label", parents)
                    if row:
                        yield row
                else:
                    yield from visit(child, childpath, parents)
            return
        if tag in {"fig", "table-wrap", "disp-formula", "supplementary-material"}:
            yield from display(node, nodepath, parents, tag)
            return
        if tag in JATS_LINE_BLOCKS:
            yield from text_and_nested(node, nodepath, JATS_LINE_BLOCKS[tag], parents)
            return
        if tag in JATS_IMAGE_TAGS:
            visual_assets.append(xml_path_locator(node, nodepath, href=node.get(XLINK_HREF) or node.get("href")))
            return
        if tag == "table":
            yield from table_records(node, nodepath, parents, None)
            return
        if tag == "list":
            for child_tag, child, childpath in xml_children(node, nodepath):
                if child_tag == "list-item":
                    yield from text_and_nested(child, childpath, "list_item", parents)
                else:
                    yield from visit(child, childpath, parents)
            return
        if tag == "alternatives":
            # Keep one accessible representation, without inventing source content from an asset path.
            choice = next(((child, childpath) for name, child, childpath in xml_children(node, nodepath)
                           if name in {"table", "disp-formula", "textual-form"}), None)
            if choice is not None:
                yield from visit(choice[0], choice[1], parents)
            else:
                for child_tag, child, childpath in xml_children(node, nodepath):
                    if child_tag in JATS_IMAGE_TAGS:
                        yield from visit(child, childpath, parents)
            return
        if tag in {"front", "article-meta", "front-stub"}:
            allowed = {"article-meta", "title-group", "abstract", "trans-abstract", "kwd-group", "custom-meta-group"}
            for child_tag, child, childpath in xml_children(node, nodepath):
                if child_tag in allowed:
                    yield from visit(child, childpath, parents)
            return
        if tag in {"body", "back", "floats-group"} and not parents:
            region = None
            for child_tag, child, childpath in xml_children(node, nodepath):
                if child_tag in JATS_SECTION_TAGS or child_tag == "app-group":
                    region = None
                    yield from visit(child, childpath, parents)
                else:
                    if region is None:
                        neutral = {"body": "Body (unsectioned)", "back": "Back matter", "floats-group": "Floats"}
                        region = new_section(child, childpath, neutral[tag], parents, inferred=True)
                    yield from visit(child, childpath, [region])
            return
        if tag == "textual-form":
            yield from text_and_nested(node, nodepath, "textual_alternative", parents)
        elif tag in {"disp-quote", "verse-group", "statement"}:
            yield from text_and_nested(node, nodepath, "paragraph", parents)
        else:
            for _, child, childpath in xml_children(node, nodepath):
                yield from visit(child, childpath, parents)

    yield from visit(root, root_path, [])
    if visual_assets:
        add_warning(manifest, "jats_visual_assets_not_read",
                    "Text of linked figure/supplement graphics was not inferred from labels or filenames.",
                    assets=visual_assets[:40], asset_count=len(visual_assets))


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
        return text_records(path, source_id, source_format == "markdown", manifest)
    if source_format == "jats":
        return jats_records(path, source_id, manifest)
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
        "coverage": {}, "warnings": [], "sections": [], "anchors_sha256": None, "_incomplete": False,
    }
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / "anchors.jsonl"
    if path in {target.resolve(), (destination / "manifest.json").resolve()}:
        raise ValueError("Source path must not be one of the output files.")
    accepted_ids = set()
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
                    accepted_ids.add(row["id"])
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
        if accepted_ids:
            try:
                unchanged = manifest["sha256"] == file_sha256(path)
            except OSError:
                unchanged = False
            if not unchanged:
                stream.seek(0)
                stream.truncate()
                accepted_ids.clear()
                manifest.update(status="failed", anchor_count=0, indexed_characters=0, sha256=None)
                manifest.pop("bibliographic_identifiers", None)
                manifest["coverage"] = {"invalidated": True, "reached_end": False}
                add_warning(manifest, "source_changed_during_index",
                            "Original changed or could not be reread. No anchors were accepted; rerun against a stable copy.")
    if source_format != "pdf":
        manifest["coverage"].setdefault("indexed_anchors", manifest["anchor_count"])
        manifest["coverage"].setdefault("reached_end", False)
    manifest.pop("_incomplete")
    manifest["sections"] = [s for s in manifest["sections"] if s.get("start_anchor_id") in accepted_ids]
    temporary.replace(target)
    manifest["anchors_sha256"] = file_sha256(target)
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
