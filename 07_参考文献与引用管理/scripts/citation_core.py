#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic citation parsing, reconciliation, conversion, and auditing.

The module has no third-party dependencies. It never treats a fuzzy duplicate
candidate or an unverified metadata record as a confirmed match.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.I)
YEAR_RE = re.compile(r"(?<!\d)((?:18|19|20|21)\d{2})(?!\d)")
ARXIV_RE = re.compile(r"(?:arxiv\s*:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)", re.I)
NUMERIC_TOKEN_RE = re.compile(r"\d+(?:\s*[-–—]\s*\d+)?")
CITE_COMMAND_RE = re.compile(
    r"\\(?P<command>(?:cite|citep|citet|citealp|citealt|citeauthor|citeyear|citeyearpar|"
    r"parencite|textcite|autocite|footcite|smartcite|supercite|citeonline))\*?"
    r"(?:\s*\[[^\]]*\]){0,2}\s*\{(?P<keys>[^}]+)\}", re.I
)
NUMERIC_BRACKET_RE = re.compile(r"\[(?P<body>\s*\d+(?:\s*(?:[,，;]|\-|–|—)\s*\d+)*)\s*\]")
SUPERSCRIPT_RE = re.compile(r"<sup>(?P<body>\s*\[?\s*\d+(?:\s*(?:[,，;]|\-|–|—)\s*\d+)*\s*\]?\s*)</sup>", re.I)
CARET_SUP_RE = re.compile(r"\^(?P<body>\d+(?:\s*(?:[,，;]|\-|–|—)\s*\d+)*)\^")
AUTHOR_NAME = r"[A-Z][A-Za-zÀ-ÖØ-öø-ÿ'’\-]+"
AUTHOR_DATE_RE = re.compile(
    rf"\((?P<author>{AUTHOR_NAME}(?:\s+et al\.|\s+(?:and|&)\s+{AUTHOR_NAME})?),\s*"
    r"(?P<year>(?:18|19|20|21)\d{2}[a-z]?)\)"
)
NARRATIVE_AUTHOR_DATE_RE = re.compile(
    rf"(?<![\w(])(?P<author>{AUTHOR_NAME}(?:\s+et al\.|\s+(?:and|&)\s+{AUTHOR_NAME})?)\s+\("
    r"(?P<year>(?:18|19|20|21)\d{2}[a-z]?)\)"
)
REFERENCE_HEADING_RE = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\d+(?:\.\d+)*[.、]?[ \t]*)?(?:references|bibliography|参考文献|文献列表)[ \t]*#*[ \t]*$",
    re.I | re.M,
)
REF_COMMAND_RE = re.compile(r"\\(?:ref|eqref|autoref|pageref|cref|Cref)\s*\{([^}]+)\}")
LABEL_RE = re.compile(r"\\label\s*\{([^}]+)\}")


class CitationError(ValueError):
    """Input cannot be processed without risking silent data loss."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_utf8(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CitationError(f"{path}: expected UTF-8 text") from exc


def clean_doi(value: Any) -> str:
    doi = str(value or "").strip()
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", doi, flags=re.I)
    return doi.rstrip(" .;,，；").lower()


def clean_arxiv(value: Any) -> str:
    text = str(value or "").strip()
    match = ARXIV_RE.search(text)
    return match.group(1).lower() if match else ""


def normalize_title(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"\\[a-zA-Z]+\s*", "", text)
    text = text.replace("{", "").replace("}", "")
    return "".join(char for char in text if char.isalnum())


def normalize_person(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return "".join(char for char in text if char.isalnum())


def authors_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    if " and " in text.lower():
        return [part.strip() for part in re.split(r"\s+and\s+", text, flags=re.I) if part.strip()]
    if ";" in text or "；" in text:
        return [part.strip() for part in re.split(r"[;；]", text) if part.strip()]
    return [text]


def first_author(record: dict[str, Any]) -> str:
    authors = authors_list(record.get("authors", record.get("author", "")))
    if not authors:
        return ""
    author = authors[0]
    if "," in author:
        author = author.split(",", 1)[0]
    else:
        parts = author.split()
        if len(parts) > 1 and all(ord(char) < 128 for char in author):
            author = parts[-1]
    return normalize_person(author)


def make_record(raw: dict[str, Any], source: str = "", index: int = 0) -> dict[str, Any]:
    record = dict(raw)
    record["id"] = str(record.get("id") or record.get("key") or f"record-{index:04d}")
    record["key"] = str(record.get("key") or "")
    record["entry_type"] = str(record.get("entry_type") or record.get("type") or "misc").lower()
    record["title"] = str(record.get("title") or "").strip()
    record["authors"] = authors_list(record.get("authors", record.get("author", "")))
    year = str(record.get("year") or record.get("date") or "")
    year_match = YEAR_RE.search(year)
    record["year"] = year_match.group(1) if year_match else year.strip()
    record["venue"] = str(record.get("venue") or record.get("journal") or record.get("booktitle") or "").strip()
    record["doi"] = clean_doi(record.get("doi"))
    record["arxiv"] = clean_arxiv(record.get("arxiv") or record.get("eprint"))
    for field in ("volume", "pages", "url", "publisher", "address", "edition", "isbn", "note"):
        record[field] = str(record.get(field) or "").strip()
    record["issue"] = str(record.get("issue") or record.get("number") or "").strip()
    record["editors"] = authors_list(record.get("editors") or record.get("editor", []))
    record["series_editors"] = authors_list(record.get("series_editors") or record.get("serieseditor", []))
    record["translators"] = authors_list(record.get("translators") or record.get("translator", []))
    if source:
        record["source_file"] = source
    return record


def split_top_level(text: str, delimiter: str = ",") -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    quote = False
    escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
        elif char == '"' and depth == 0:
            quote = not quote
        elif not quote and char in "{(":
            depth += 1
        elif not quote and char in "})":
            depth -= 1
        elif char == delimiter and depth == 0 and not quote:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return parts


def strip_bib_value(value: str) -> str:
    value = value.strip().rstrip(",").strip()
    if len(value) >= 2 and ((value[0] == "{" and value[-1] == "}") or (value[0] == '"' and value[-1] == '"')):
        return value[1:-1].strip()
    return value


def parse_bibtex(text: str, source: str = "") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    cursor = 0
    while True:
        at = text.find("@", cursor)
        if at < 0:
            break
        type_match = re.match(r"@\s*([A-Za-z]+)\s*([({])", text[at:])
        if not type_match:
            cursor = at + 1
            continue
        entry_type = type_match.group(1).lower()
        opener = type_match.group(2)
        closer = "}" if opener == "{" else ")"
        open_pos = at + type_match.end() - 1
        depth = 0
        quote = False
        escaped = False
        close_pos = -1
        for index in range(open_pos, len(text)):
            char = text[index]
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
            elif char == '"':
                quote = not quote
            elif not quote and char == opener:
                depth += 1
            elif not quote and char == closer:
                depth -= 1
                if depth == 0:
                    close_pos = index
                    break
        if close_pos < 0:
            raise CitationError(f"{source or 'BibTeX input'}: unbalanced entry beginning at byte {at}")
        body = text[open_pos + 1:close_pos]
        cursor = close_pos + 1
        if entry_type in {"comment", "preamble", "string"}:
            continue
        fields = split_top_level(body)
        key = fields[0].strip()
        if not key:
            raise CitationError(f"{source or 'BibTeX input'}: empty citation key")
        raw: dict[str, Any] = {"id": key, "key": key, "entry_type": entry_type, "raw": text[at:close_pos + 1]}
        for field_text in fields[1:]:
            if "=" not in field_text:
                continue
            name, value = field_text.split("=", 1)
            raw[name.strip().lower()] = strip_bib_value(value)
        if not raw.get("arxiv") and str(raw.get("archiveprefix", "")).lower() == "arxiv":
            raw["arxiv"] = raw.get("eprint", "")
        records.append(make_record(raw, source, len(records) + 1))
    if not records and text.strip():
        raise CitationError(f"{source or 'BibTeX input'}: no valid BibTeX entries found")
    return records


RIS_TYPE_MAP = {
    "JOUR": "article", "MGZN": "article", "NEWS": "article", "CONF": "inproceedings",
    "CPAPER": "inproceedings", "BOOK": "book", "CHAP": "incollection", "THES": "phdthesis",
    "RPRT": "techreport", "ELEC": "misc", "WEB": "misc", "GEN": "misc",
}


def parse_ris(text: str, source: str = "") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    last_tag = ""
    for line_no, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$", line)
        if match:
            tag, value = match.group(1), match.group(2).strip()
            last_tag = tag
            if tag == "TY":
                if current is not None:
                    raise CitationError(f"{source}: nested RIS record at line {line_no}")
                current = {"entry_type": RIS_TYPE_MAP.get(value.upper(), "misc"), "ris_type": value.upper()}
            elif tag == "ER":
                if current is not None:
                    records.append(make_record(current, source, len(records) + 1))
                    current = None
            elif current is not None:
                if tag in {"AU", "A1"}:
                    current.setdefault("authors", []).append(value)
                elif tag == "A2":
                    current.setdefault("editors", []).append(value)
                elif tag == "A3":
                    current.setdefault("series_editors", []).append(value)
                elif tag == "A4":
                    current.setdefault("translators", []).append(value)
                elif tag in {"TI", "T1"}:
                    current["title"] = value
                elif tag in {"T2", "JO", "JF", "JA", "BT"}:
                    current["venue"] = value
                elif tag in {"PY", "Y1", "DA"}:
                    current["year"] = value
                elif tag == "DO":
                    current["doi"] = value
                elif tag == "UR":
                    current["url"] = value
                elif tag == "VL":
                    current["volume"] = value
                elif tag == "IS":
                    current["issue"] = value
                elif tag == "SP":
                    current["pages"] = value
                elif tag == "EP":
                    current["pages"] = str(current.get("pages", "")) + ("-" if current.get("pages") else "") + value
                elif tag == "ID":
                    current["id"] = value
                elif tag == "PB":
                    current["publisher"] = value
                elif tag == "CY":
                    current["address"] = value
                elif tag == "ET":
                    current["edition"] = value
                elif tag == "SN":
                    current["isbn"] = value
                elif tag == "N1":
                    arxiv = clean_arxiv(value)
                    if arxiv and re.fullmatch(r"\s*arXiv\s*:\s*\S+\s*", value, re.I):
                        current["arxiv"] = arxiv
                    else:
                        current["note"] = str(current.get("note", "")) + ("; " if current.get("note") else "") + value
                        if arxiv:
                            current["arxiv"] = arxiv
        elif current is not None and line.strip() and last_tag:
            # RIS permits continuation lines; retain them in the previous field.
            if last_tag in {"AU", "A1"} and current.get("authors"):
                current["authors"][-1] += " " + line.strip()
            elif last_tag in {"TI", "T1"}:
                current["title"] = str(current.get("title", "")) + " " + line.strip()
            elif last_tag == "N1":
                current["note"] = str(current.get("note", "")) + " " + line.strip()
    if current is not None:
        raise CitationError(f"{source or 'RIS input'}: final record lacks ER  - terminator")
    if not records and text.strip():
        raise CitationError(f"{source or 'RIS input'}: no RIS records found")
    return records


def parse_json_records(text: str, source: str = "") -> list[dict[str, Any]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CitationError(f"{source}: invalid JSON: {exc}") from exc
    if isinstance(data, dict):
        containers = [key for key in ("records", "references", "items") if key in data]
        if len(containers) != 1:
            raise CitationError(f"{source}: expected exactly one of records, references, or items")
        data = data[containers[0]]
    if not isinstance(data, list):
        raise CitationError(f"{source}: expected a record list or an object containing records")
    invalid = [index for index, item in enumerate(data) if not isinstance(item, dict)]
    if invalid:
        raise CitationError(f"{source}: non-object records at zero-based indices {invalid}")
    return [make_record(item, source, index) for index, item in enumerate(data, 1)]


def parse_numbered_references(text: str, source: str = "") -> list[dict[str, Any]]:
    matches = list(re.finditer(r"(?m)^\s*(?:\[(?P<bracket>\d+)\]|(?P<paren>\d+)[.)])\s+", text))
    records: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        number = int(match.group("bracket") or match.group("paren"))
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        raw = text[match.end():end].strip()
        doi_match = re.search(r"10\.\d{4,9}/[^\s,;，；]+", raw, re.I)
        url_match = re.search(r"https?://[^\s]+", raw, re.I)
        url = url_match.group(0).rstrip(" .;,，；") if url_match and "doi.org/" not in url_match.group(0).lower() else ""
        arxiv = clean_arxiv(raw)
        record: dict[str, Any] = {
            "id": f"n:{number}", "original_number": number, "raw": raw, "preserve_raw": True,
            "entry_type": "misc", "title": "", "doi": clean_doi(doi_match.group(0)) if doi_match else "",
            "arxiv": arxiv, "url": url, "year": "", "parse_warnings": [],
        }
        type_match = re.search(r"\[(J(?:/OL)?|C|M|D|R|EB/OL)\]", raw, re.I)
        if type_match:
            before = raw[:type_match.start()].strip()
            after = raw[type_match.end():].strip(" .\t")
            record["entry_type"] = {"j": "article", "j/ol": "article", "c": "inproceedings", "m": "book", "d": "phdthesis", "r": "techreport"}.get(type_match.group(1).lower(), "misc")
            split_candidates = list(re.finditer(r"\.\s+", before))
            for separator in split_candidates:
                possible_title = before[separator.end():].strip()
                if possible_title and not re.match(r"^(?:and|&)\b", possible_title, re.I):
                    record["authors"] = authors_list(before[:separator.start()])
                    record["title"] = possible_title.strip(" .")
                    break
            year_match = YEAR_RE.search(after)
            if year_match:
                record["year"] = year_match.group(1)
                record["venue"] = after[:year_match.start()].strip(" ,.")
                remainder = after[year_match.end():].strip(" ,.")
                publication = re.match(r"^(?:(?P<volume>[\w.-]+))?(?:\((?P<issue>[^)]+)\))?(?::\s*(?P<pages>[\w.-]+))?", remainder)
                if publication:
                    for field in ("volume", "issue", "pages"):
                        record[field] = publication.group(field) or ""
        if not record["title"]:
            record["title"] = raw
            record["title_is_raw"] = True
            record["parse_warnings"].append("Title/authors were not confidently structured; raw entry is preserved for GB/T output.")
        records.append(make_record(record, source, index + 1))
        records[-1].update({"original_number": number, "raw": raw, "preserve_raw": True, "title_is_raw": bool(record.get("title_is_raw")), "parse_warnings": record["parse_warnings"]})
    if not records and text.strip():
        raise CitationError(f"{source or 'reference list'}: no numbered entries found")
    return records


def parse_bibitems(text: str, source: str = "") -> list[dict[str, Any]]:
    """Parse embedded thebibliography entries for audit, not automatic rewrite."""
    matches = list(re.finditer(r"\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}\s*", text))
    records: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        raw = text[match.end():end]
        raw = re.sub(r"\\end\{thebibliography\}", "", raw).strip()
        key = match.group(1).strip()
        doi_match = re.search(r"10\.\d{4,9}/[^\s,;，]+", raw, re.I)
        year_match = YEAR_RE.search(raw)
        records.append(make_record({
            "id": key, "key": key, "entry_type": "misc", "title": raw,
            "title_is_raw": True, "raw": raw, "year": year_match.group(1) if year_match else "",
            "doi": clean_doi(doi_match.group(0)) if doi_match else "", "arxiv": clean_arxiv(raw),
        }, source, index + 1))
        records[-1]["title_is_raw"] = True
        records[-1]["raw"] = raw
    if not records and text.strip():
        raise CitationError(f"{source or 'thebibliography'}: no bibitem entries found")
    return records


def load_library(path: Path) -> list[dict[str, Any]]:
    text = read_utf8(path)
    suffix = path.suffix.lower()
    if suffix == ".bib":
        return parse_bibtex(text, str(path))
    if suffix == ".ris":
        return parse_ris(text, str(path))
    if suffix == ".json":
        return parse_json_records(text, str(path))
    return parse_numbered_references(text, str(path))


def split_reference_section(manuscript: str) -> tuple[str, str, str]:
    tex_match = re.search(r"\\begin\{thebibliography\}", manuscript)
    heading_match = REFERENCE_HEADING_RE.search(manuscript)
    candidates = [match for match in (tex_match, heading_match) if match]
    if not candidates:
        return manuscript, "", ""
    match = min(candidates, key=lambda item: item.start())
    heading_end = manuscript.find("\n", match.start())
    if heading_end < 0:
        heading_end = len(manuscript)
    else:
        heading_end += 1
    return manuscript[:match.start()], manuscript[match.start():heading_end], manuscript[heading_end:]


def mask_nonprose(text: str) -> str:
    chars = list(text)
    spans: list[tuple[int, int]] = []
    for pattern in (r"(?s)```.*?```", r"(?s)\\begin\{verbatim\}.*?\\end\{verbatim\}"):
        spans.extend(match.span() for match in re.finditer(pattern, text))
    for match in re.finditer(r"(?m)(?<!\\)%.*$", text):
        spans.append(match.span())
    for start, end in spans:
        for index in range(start, end):
            if chars[index] != "\n":
                chars[index] = " "
    return "".join(chars)


def expand_numbers(body: str) -> list[int]:
    numbers: list[int] = []
    for part in re.split(r"[,，;]", body):
        part = part.strip()
        if not part:
            continue
        range_match = re.fullmatch(r"(\d+)\s*[-–—]\s*(\d+)", part)
        if range_match:
            low, high = int(range_match.group(1)), int(range_match.group(2))
            if high < low:
                raise CitationError(f"Reversed numeric citation range is unsafe: {part}")
            if high - low > 10000:
                raise CitationError(f"Numeric citation range exceeds safety limit: {part}")
            numbers.extend(range(low, high + 1))
        elif part.isdigit():
            numbers.append(int(part))
    return numbers


def compress_numbers(numbers: Iterable[int]) -> str:
    ordered = sorted(set(numbers))
    if not ordered:
        return ""
    groups: list[str] = []
    start = previous = ordered[0]
    for number in ordered[1:]:
        if number == previous + 1:
            previous = number
            continue
        groups.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = number
    groups.append(str(start) if start == previous else f"{start}-{previous}")
    return ",".join(groups)


def line_column(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_newline = text.rfind("\n", 0, offset)
    return line, offset - last_newline


def sentence_boundary(text: str, index: int) -> bool:
    char = text[index]
    if char not in ".!?。！？":
        return False
    if char == ".":
        before = text[index - 1] if index else ""
        after = text[index + 1] if index + 1 < len(text) else ""
        if before.isdigit() and after.isdigit():
            return False
        prefix = text[:index].rstrip()
        word = re.search(r"([A-Za-z]+)$", prefix)
        if word and (len(word.group(1)) == 1 or word.group(1).lower() in {"al", "cf", "dr", "eq", "fig", "eg", "ie", "mr", "ms", "ref", "vs"}):
            return False
    if char in ".!?" and index + 1 < len(text) and not text[index + 1].isspace():
        return False
    return True


def sentence_context(text: str, start: int, end: int) -> str:
    left = 0
    for index in range(start - 1, -1, -1):
        if sentence_boundary(text, index):
            left = index + 1
            break
        if text[index] == "\n" and index > 0 and text[index - 1] == "\n":
            left = index + 1
            break
    right = len(text)
    for index in range(end, len(text)):
        if sentence_boundary(text, index):
            right = index + 1
            break
        if text[index] == "\n" and index + 1 < len(text) and text[index + 1] == "\n":
            right = index
            break
    return text[left:right].strip()


def extract_citations(body: str) -> list[dict[str, Any]]:
    masked = mask_nonprose(body)
    occurrences: list[dict[str, Any]] = []
    occupied: list[tuple[int, int]] = []

    def add(match: re.Match[str], kind: str, numbers: list[int] | None = None, keys: list[str] | None = None) -> None:
        start, end = match.span()
        if any(start < used_end and end > used_start for used_start, used_end in occupied):
            return
        occupied.append((start, end))
        line, column = line_column(body, start)
        occurrences.append({
            "occurrence_id": "", "kind": kind, "marker": body[start:end], "start": start, "end": end,
            "line": line, "column": column, "numbers": numbers or [], "keys": keys or [],
            "claim_text": sentence_context(body, start, end), "support_status": "unverified",
            "evidence_quote": "", "evidence_location": "", "source_id": "", "rationale": "Awaiting claim-source review.",
        })

    for match in CITE_COMMAND_RE.finditer(masked):
        keys = [key.strip() for key in match.group("keys").split(",") if key.strip()]
        add(match, "bibtex-key", keys=keys)
    for pattern, kind in ((NUMERIC_BRACKET_RE, "numeric-bracket"), (SUPERSCRIPT_RE, "numeric-superscript"), (CARET_SUP_RE, "numeric-caret")):
        for match in pattern.finditer(masked):
            body_text = match.group("body").strip().strip("[]")
            add(match, kind, numbers=expand_numbers(body_text))
    for match in AUTHOR_DATE_RE.finditer(masked):
        add(match, "author-date", keys=[match.group("author"), match.group("year")])
    for match in NARRATIVE_AUTHOR_DATE_RE.finditer(masked):
        add(match, "author-date", keys=[match.group("author"), match.group("year")])
    occurrences.sort(key=lambda item: (item["start"], item["end"]))
    for index, occurrence in enumerate(occurrences, 1):
        occurrence["occurrence_id"] = f"cite-{index:04d}"
    return occurrences


def normalized_authors(record: dict[str, Any]) -> list[str]:
    return [normalize_person(author) for author in authors_list(record.get("authors", []))]


def identity_conflicts(left: dict[str, Any], right: dict[str, Any]) -> dict[str, bool]:
    left_doi, right_doi = clean_doi(left.get("doi")), clean_doi(right.get("doi"))
    left_arxiv, right_arxiv = clean_arxiv(left.get("arxiv")), clean_arxiv(right.get("arxiv"))
    left_title, right_title = normalize_title(left.get("title")), normalize_title(right.get("title"))
    similarity = SequenceMatcher(None, left_title, right_title).ratio() if left_title and right_title else 0.0
    left_authors, right_authors = normalized_authors(left), normalized_authors(right)
    left_type, right_type = str(left.get("entry_type", "misc")), str(right.get("entry_type", "misc"))
    return {
        "doi_conflict": bool(left_doi and right_doi and left_doi != right_doi),
        "arxiv_conflict": bool(left_arxiv and right_arxiv and left_arxiv != right_arxiv),
        "author_conflict": bool(first_author(left) and first_author(right) and first_author(left) != first_author(right)),
        "author_list_conflict": bool(left_authors and right_authors and left_authors != right_authors),
        "year_conflict": bool(str(left.get("year", "")) and str(right.get("year", "")) and str(left.get("year")) != str(right.get("year"))),
        "title_conflict": bool(left_title and right_title and similarity < 0.90),
        "entry_type_conflict": bool(left_type != "misc" and right_type != "misc" and left_type != right_type),
    }


def ensure_unique_record_ids(records: list[dict[str, Any]]) -> None:
    ids = [str(record.get("id", "")) for record in records]
    duplicates = sorted({record_id for record_id in ids if not record_id or ids.count(record_id) > 1})
    if duplicates:
        raise CitationError(f"Record IDs must be nonempty and unique; duplicates: {duplicates}")


def duplicate_reason(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any] | None:
    reasons: list[dict[str, Any]] = []
    left_doi, right_doi = clean_doi(left.get("doi")), clean_doi(right.get("doi"))
    left_arxiv, right_arxiv = clean_arxiv(left.get("arxiv")), clean_arxiv(right.get("arxiv"))
    left_title, right_title = normalize_title(left.get("title")), normalize_title(right.get("title"))
    if left_doi and left_doi == right_doi:
        reasons.append({"basis": "doi_exact", "value": left_doi, "strength": "strong"})
    if left_arxiv and left_arxiv == right_arxiv:
        reasons.append({"basis": "arxiv_exact", "value": left_arxiv, "strength": "strong"})
    if left_title and left_title == right_title:
        reasons.append({"basis": "title_exact", "value": left_title, "strength": "strong"})
    left_aliases = {normalize_title(item) for item in left.get("alternate_titles", []) if normalize_title(item)}
    right_aliases = {normalize_title(item) for item in right.get("alternate_titles", []) if normalize_title(item)}
    if (left_aliases & ({right_title} | right_aliases)) or (right_aliases & ({left_title} | left_aliases)):
        reasons.append({"basis": "declared_title_alias", "strength": "review"})
    similarity = SequenceMatcher(None, left_title, right_title).ratio() if left_title and right_title else 0.0
    if similarity >= 0.94 and left_title != right_title:
        reasons.append({"basis": "title_similarity", "value": round(similarity, 4), "strength": "review"})
    if not reasons:
        return None
    conflicts = identity_conflicts(left, right)
    version_relation = bool((left_arxiv and right_doi) or (right_arxiv and left_doi) or conflicts["doi_conflict"] or conflicts["arxiv_conflict"] or conflicts["entry_type_conflict"])
    strong_identifier = any(reason["basis"] in {"doi_exact", "arxiv_exact"} for reason in reasons)
    exact_title = any(reason["basis"] == "title_exact" for reason in reasons)
    eligible = not any(conflicts.values()) and (strong_identifier or (exact_title and not version_relation))
    if version_relation:
        reasons.append({"basis": "version_or_identifier_candidate", "strength": "review"})
    return {
        "candidate_id": f"dup:{left['id']}:{right['id']}", "record_ids": [left["id"], right["id"]],
        "reasons": reasons, "title_similarity": round(similarity, 4), **conflicts,
        "auto_merge_eligible": eligible, "requires_review": not eligible,
        "decision": "candidate_only" if not eligible else "safe_exact_merge_candidate",
    }


def duplicate_candidates(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ensure_unique_record_ids(records)
    candidates: list[dict[str, Any]] = []
    for left_index, left in enumerate(records):
        for right in records[left_index + 1:]:
            candidate = duplicate_reason(left, right)
            if candidate:
                candidates.append(candidate)
    return candidates


def merge_exact_records(records: list[dict[str, Any]], candidates: list[dict[str, Any]], merge_exact: bool = True, approved_pairs: set[frozenset[str]] | None = None, rejected_pairs: set[frozenset[str]] | None = None) -> tuple[list[dict[str, Any]], dict[str, str], list[dict[str, Any]]]:
    ensure_unique_record_ids(records)
    approved_pairs = approved_pairs or set()
    rejected_pairs = rejected_pairs or set()
    parent = {record["id"]: record["id"] for record in records}
    by_id = {record["id"]: record for record in records}
    change_log: list[dict[str, Any]] = []

    def root(record_id: str) -> str:
        while parent[record_id] != record_id:
            parent[record_id] = parent[parent[record_id]]
            record_id = parent[record_id]
        return record_id

    if merge_exact:
        for candidate in candidates:
            left, right = candidate["record_ids"]
            pair = frozenset((left, right))
            evidence_approved = pair in approved_pairs
            if pair in rejected_pairs:
                continue
            if not candidate["auto_merge_eligible"] and not evidence_approved:
                continue
            left_root, right_root = root(left), root(right)
            if left_root == right_root:
                continue
            left_members = [record for record in records if root(record["id"]) == left_root]
            right_members = [record for record in records if root(record["id"]) == right_root]
            group_conflicts = []
            rejected_group_pairs = []
            for left_member in left_members:
                for right_member in right_members:
                    conflicts = identity_conflicts(left_member, right_member)
                    member_pair = frozenset((left_member["id"], right_member["id"]))
                    if member_pair in rejected_pairs:
                        rejected_group_pairs.append([left_member["id"], right_member["id"]])
                    if any(conflicts.values()) and member_pair not in approved_pairs:
                        group_conflicts.append({"record_ids": [left_member["id"], right_member["id"]], "conflicts": sorted(key for key, value in conflicts.items() if value)})
            if rejected_group_pairs or group_conflicts:
                change_log.append({"action": "reject_transitive_merge", "candidate_id": candidate["candidate_id"], "group_conflicts": group_conflicts, "explicitly_separated_pairs": rejected_group_pairs})
                continue
            # Prefer the more complete/published record as stable survivor.
            def score(record_id: str) -> tuple[int, int, str]:
                record = by_id[record_id]
                completeness = sum(bool(record.get(field)) for field in ("title", "authors", "year", "venue", "volume", "issue", "pages", "doi", "url"))
                return (1 if record.get("doi") and not record.get("arxiv") else 0, completeness, record_id)
            survivor, absorbed = (left_root, right_root) if score(left_root) >= score(right_root) else (right_root, left_root)
            parent[absorbed] = survivor

    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(root(record["id"]), []).append(record)
    merged_records: list[dict[str, Any]] = []
    id_map: dict[str, str] = {}
    for group in groups.values():
        survivor_id = root(group[0]["id"])
        survivor = dict(by_id[survivor_id])
        absorbed_ids = sorted(record["id"] for record in group if record["id"] != survivor_id)
        conflicts: list[dict[str, Any]] = []
        for other in group:
            if other["id"] == survivor_id:
                continue
            for field in ("title", "year", "venue", "volume", "issue", "pages", "doi", "arxiv", "url", "publisher", "address", "edition", "isbn", "note"):
                if not survivor.get(field) and other.get(field):
                    survivor[field] = other[field]
                elif survivor.get(field) and other.get(field) and str(survivor[field]) != str(other[field]):
                    conflicts.append({"field": field, "retained": survivor[field], "absorbed": other[field], "absorbed_record_id": other["id"]})
            if normalized_authors(other) != normalized_authors(survivor) and other.get("authors") and survivor.get("authors"):
                conflicts.append({"field": "authors", "retained": survivor["authors"], "absorbed": other["authors"], "absorbed_record_id": other["id"]})
            if len(other.get("authors", [])) > len(survivor.get("authors", [])) and not normalized_authors(survivor):
                survivor["authors"] = other["authors"]
            for role in ("editors", "series_editors", "translators"):
                if not survivor.get(role) and other.get(role):
                    survivor[role] = other[role]
                elif survivor.get(role) and other.get(role) and survivor[role] != other[role]:
                    conflicts.append({"field": role, "retained": survivor[role], "absorbed": other[role], "absorbed_record_id": other["id"]})
        absorbed_raw_entries = [{"record_id": record["id"], "raw": record["raw"]} for record in group if record["id"] != survivor_id and record.get("raw")]
        if absorbed_raw_entries:
            survivor["absorbed_raw_entries"] = list(survivor.get("absorbed_raw_entries", [])) + absorbed_raw_entries
        survivor["source_record_ids"] = sorted(record["id"] for record in group)
        if group[0].get("original_number") is not None:
            survivor["original_number"] = min(int(record["original_number"]) for record in group)
        merged_records.append(survivor)
        for record in group:
            id_map[record["id"]] = survivor_id
        if absorbed_ids:
            group_ids = set(record["id"] for record in group)
            approved_candidate_ids = [candidate["candidate_id"] for candidate in candidates if frozenset(candidate["record_ids"]) in approved_pairs and set(candidate["record_ids"]).issubset(group_ids)]
            change_log.append({"action": "merge_exact_duplicates", "survivor_id": survivor_id, "absorbed_record_ids": absorbed_ids, "field_conflicts_retained": conflicts, "absorbed_raw_entries": absorbed_raw_entries, "evidence_approved_candidate_ids": approved_candidate_ids})
    return merged_records, id_map, change_log


def cross_reference_audit(body: str) -> dict[str, Any]:
    masked = mask_nonprose(body)
    labels = {label.strip() for match in LABEL_RE.finditer(masked) for label in [match.group(1)]}
    refs = {label.strip() for match in REF_COMMAND_RE.finditer(masked) for label in match.group(1).split(",") if label.strip()}
    return {"labels": sorted(labels), "references": sorted(refs), "undefined_labels": sorted(refs - labels), "unused_labels": sorted(labels - refs)}


def author_surnames(record: dict[str, Any]) -> list[str]:
    return [first_author({"authors": [author]}) for author in authors_list(record.get("authors", []))]


def match_author_date(occurrence: dict[str, Any], records: list[dict[str, Any]]) -> list[str]:
    if occurrence["kind"] != "author-date":
        return []
    author, year = occurrence["keys"]
    author = re.sub(r"\s+et al\.$", "", author)
    cited_names = re.split(r"\s+(?:and|&)\s+", author)
    expected = [first_author({"authors": [name]}) for name in cited_names]
    year = year[:4]
    matches = []
    for record in records:
        surnames = author_surnames(record)
        if len(surnames) >= len(expected) and surnames[:len(expected)] == expected and str(record.get("year", "")) == year:
            matches.append(record["id"])
    return matches


def build_audit(manuscript: str, records: list[dict[str, Any]], source_id: str = "manuscript") -> dict[str, Any]:
    body, heading, reference_text = split_reference_section(manuscript)
    occurrences = extract_citations(body)
    candidates = duplicate_candidates(records)
    by_id = {record["id"]: record for record in records}
    by_key = {record["key"]: record for record in records if record.get("key")}
    number_to_id = {int(record["original_number"]): record["id"] for record in records if str(record.get("original_number", "")).isdigit()}
    issues: list[dict[str, Any]] = []

    def issue(code: str, severity: str, message: str, **extra: Any) -> None:
        issues.append({"code": code, "severity": severity, "message": message, **extra})

    cited_numbers: list[int] = []
    cited_keys: list[str] = []
    for occurrence in occurrences:
        refs: list[str] = []
        if occurrence["kind"].startswith("numeric"):
            cited_numbers.extend(occurrence["numbers"])
            for number in occurrence["numbers"]:
                if number in number_to_id:
                    refs.append(number_to_id[number])
                else:
                    issue("missing_list_number", "error", f"Citation [{number}] has no reference-list entry.", occurrence_id=occurrence["occurrence_id"], number=number)
        elif occurrence["kind"] == "bibtex-key":
            cited_keys.extend(occurrence["keys"])
            for key in occurrence["keys"]:
                if key in by_key:
                    refs.append(by_key[key]["id"])
                else:
                    issue("undefined_bibkey", "error", f"Citation key {key!r} is absent from the supplied library.", occurrence_id=occurrence["occurrence_id"], key=key)
        else:
            refs = match_author_date(occurrence, records)
            if not refs:
                issue("unresolved_author_date", "warning", "Author-date citation could not be resolved uniquely from local metadata.", occurrence_id=occurrence["occurrence_id"])
            elif len(refs) > 1:
                issue("ambiguous_author_date", "warning", "Author-date citation matches multiple records.", occurrence_id=occurrence["occurrence_id"], record_ids=refs)
        occurrence["record_ids"] = refs

    list_numbers = [int(record["original_number"]) for record in records if str(record.get("original_number", "")).isdigit()]
    unique_numbers = sorted(set(list_numbers))
    duplicate_list_numbers = sorted({number for number in list_numbers if list_numbers.count(number) > 1})
    uncited = sorted(set(unique_numbers) - set(cited_numbers))
    expected = list(range(1, len(unique_numbers) + 1))
    if unique_numbers and unique_numbers != expected:
        issue("noncontinuous_list", "error", "Reference-list numbers are not continuous from 1.", actual=unique_numbers, expected=expected)
    if duplicate_list_numbers:
        issue("duplicate_list_numbers", "error", "Reference-list numbers occur more than once.", numbers=duplicate_list_numbers)
    if uncited:
        issue("uncited_records", "warning", "Reference-list entries are not cited in the manuscript body.", numbers=uncited)
    first_appearance = list(dict.fromkeys(cited_numbers))
    if first_appearance and first_appearance != sorted(first_appearance):
        issue("citation_order", "error", "Numeric citations do not follow first-appearance order.", first_appearance=first_appearance)
    uncited_keys = sorted(set(by_key) - set(cited_keys))
    if uncited_keys:
        issue("uncited_bibkeys", "warning", "BibTeX entries are not cited in the manuscript body.", keys=uncited_keys)
    for record in records:
        if not record.get("title"):
            issue("missing_title", "error", "A reference record has no title.", record_id=record["id"])
        if record.get("doi") and not DOI_RE.fullmatch(clean_doi(record["doi"])):
            issue("invalid_doi_syntax", "error", "DOI fails structural syntax validation; this is not an existence verdict.", record_id=record["id"], doi=record["doi"])
    cross_refs = cross_reference_audit(body)
    if cross_refs["undefined_labels"]:
        issue("undefined_cross_reference", "error", "A TeX cross-reference has no matching label.", labels=cross_refs["undefined_labels"])
    for candidate in candidates:
        issue("duplicate_candidate", "warning", "Potential duplicate records require the indicated review path.", candidate_id=candidate["candidate_id"], record_ids=candidate["record_ids"], auto_merge_eligible=candidate["auto_merge_eligible"])
    errors = [item for item in issues if item["severity"] == "error"]
    return {
        "schema_version": "1.0", "synthetic_example": False, "source_id": source_id,
        "reference_heading": heading.strip(), "records": records, "citation_occurrences": occurrences,
        "duplicate_candidates": candidates, "issues": issues, "cross_references": cross_refs,
        "numbering": {"list_numbers": list_numbers, "cited_numbers": sorted(set(cited_numbers)), "uncited_numbers": uncited, "first_appearance": first_appearance},
        "summary": {"records": len(records), "citation_occurrences": len(occurrences), "duplicate_candidates": len(candidates), "errors": len(errors), "warnings": len(issues) - len(errors)},
        "passed": not errors,
        "verification_note": "Local parsing and consistency checks only. DOI existence, metadata accuracy, and claim support require independent evidence.",
    }


def metadata_delta(record: dict[str, Any], source: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    deltas: list[dict[str, Any]] = []
    uncompared: list[str] = []
    for field in ("title", "authors", "year", "venue", "volume", "issue", "pages", "doi", "arxiv"):
        local_value = record.get(field, "")
        external_value = source.get(field, "")
        if external_value in ("", [], None):
            uncompared.append(field)
            continue
        if field == "title":
            same = normalize_title(local_value) == normalize_title(external_value)
        elif field == "authors":
            same = normalized_authors(record) == normalized_authors(source)
        else:
            same = str(local_value or "").strip().casefold() == str(external_value or "").strip().casefold()
        if not same:
            deltas.append({"field": field, "local": local_value, "independent": external_value})
    return deltas, uncompared


def compare_metadata(records: list[dict[str, Any]], snapshot: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ensure_unique_record_ids(records)
    external = [make_record(item, str(item.get("source_file", "metadata_snapshot")), index) for index, item in enumerate(snapshot, 1)]
    by_doi: dict[str, list[dict[str, Any]]] = {}
    by_arxiv: dict[str, list[dict[str, Any]]] = {}
    by_title: dict[str, list[dict[str, Any]]] = {}
    for source in external:
        if source.get("doi"):
            by_doi.setdefault(source["doi"], []).append(source)
        if source.get("arxiv"):
            by_arxiv.setdefault(source["arxiv"], []).append(source)
        if normalize_title(source.get("title")):
            by_title.setdefault(normalize_title(source["title"]), []).append(source)
    reports: list[dict[str, Any]] = []
    for record in records:
        candidates: list[dict[str, Any]] = []
        if record.get("doi"):
            candidates.extend(by_doi.get(record["doi"], []))
        if record.get("arxiv"):
            candidates.extend(by_arxiv.get(record["arxiv"], []))
        if not candidates and normalize_title(record.get("title")):
            candidates.extend(by_title.get(normalize_title(record["title"]), []))
        candidates = list({id(source): source for source in candidates}.values())
        if not candidates:
            reports.append({"record_id": record["id"], "status": "unverified", "reason": "No matching independent metadata record supplied.", "field_deltas": [], "source_id": "", "source_url": "", "retrieved_at": ""})
            continue
        comparisons = []
        for source in candidates:
            deltas, uncompared = metadata_delta(record, source)
            provenance_ok = bool(source.get("source_id") and source.get("retrieved_at"))
            comparisons.append({"source": source, "deltas": deltas, "uncompared": uncompared, "provenance_ok": provenance_ok})
        signatures = {json.dumps([[delta["field"], str(delta["independent"])] for delta in item["deltas"]], ensure_ascii=False, sort_keys=True) for item in comparisons}
        first = comparisons[0]
        source = first["source"]
        if any(not item["provenance_ok"] for item in comparisons):
            status = "unverified"
            reason = "Independent record lacks source_id or retrieved_at provenance."
        elif len(signatures) > 1:
            status = "conflict"
            reason = "Multiple independent records for the same identifier disagree; none was silently preferred."
        elif first["deltas"]:
            status = "mismatch"
            reason = "Independent metadata contradicts one or more supplied fields."
        else:
            status = "match"
            reason = "Compared fields agree; fields absent from the snapshot remain uncompared."
        reports.append({
            "record_id": record["id"], "status": status, "reason": reason,
            "field_deltas": first["deltas"], "uncompared_fields": first["uncompared"],
            "source_id": source.get("source_id", ""), "source_url": source.get("url", ""), "retrieved_at": source.get("retrieved_at", ""),
            "candidate_count": len(candidates),
            "candidate_comparisons": [{"source_id": item["source"].get("source_id", ""), "field_deltas": item["deltas"], "provenance_ok": item["provenance_ok"]} for item in comparisons] if len(candidates) > 1 else [],
            "note": "Field comparison against the supplied independent snapshot; not a claim-support verdict.",
        })
    return reports


def apply_support_reviews(audit: dict[str, Any], reviews: list[dict[str, Any]]) -> dict[str, Any]:
    review_ids = [review.get("occurrence_id") for review in reviews if isinstance(review, dict)]
    if len(review_ids) != len(reviews) or len(set(review_ids)) != len(review_ids):
        raise CitationError("Reviews must be objects with unique occurrence_id values")
    by_id = {review.get("occurrence_id"): review for review in reviews}
    allowed = {"supported", "partially_supported", "unsupported", "unverified"}
    seen: set[str] = set()
    for occurrence in audit.get("citation_occurrences", []):
        review = by_id.get(occurrence["occurrence_id"])
        if not review:
            continue
        seen.add(occurrence["occurrence_id"])
        status = str(review.get("support_status", "unverified"))
        if status not in allowed:
            raise CitationError(f"{occurrence['occurrence_id']}: invalid support_status {status!r}")
        quote = str(review.get("evidence_quote", "")).strip()
        location = str(review.get("evidence_location", "")).strip()
        rationale = str(review.get("rationale", "")).strip()
        source_id = str(review.get("source_id", "")).strip()
        if status != "unverified" and (not quote or not location or not source_id or not rationale):
            raise CitationError(f"{occurrence['occurrence_id']}: non-unverified verdict needs evidence_quote, evidence_location, source_id, and rationale")
        if status == "unverified" and not rationale:
            raise CitationError(f"{occurrence['occurrence_id']}: unverified verdict needs a rationale")
        for field in ("support_status", "evidence_quote", "evidence_location", "source_id", "rationale"):
            occurrence[field] = review.get(field, occurrence.get(field, ""))
    missing = sorted(set(by_id) - seen)
    if missing:
        raise CitationError(f"Reviews reference unknown occurrence IDs: {missing}")
    audit["support_review_complete"] = all(item.get("support_status") in {"supported", "partially_supported", "unsupported"} for item in audit.get("citation_occurrences", []))
    return audit


def bibtex_escape(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    depth = 0
    escaped = False
    balanced = True
    for char in text:
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
        elif char == "{":
            depth += 1
        elif char == "}":
            if depth == 0:
                balanced = False
                break
            depth -= 1
    if depth != 0:
        balanced = False
    return text if balanced else text.replace("{", r"\{").replace("}", r"\}")


def render_bibtex(records: list[dict[str, Any]]) -> str:
    entries: list[str] = []
    used: set[str] = set()
    for index, record in enumerate(records, 1):
        key = str(record.get("key") or record.get("id") or f"ref{index}")
        if re.search(r"[\s,{}()@]", key):
            raise CitationError(f"Unsafe BibTeX key requires explicit remapping: {key!r}")
        if key in used:
            raise CitationError(f"Duplicate BibTeX key in output: {key!r}")
        used.add(key)
        entry_type = record.get("entry_type", "misc") if record.get("entry_type") in {"article", "book", "inproceedings", "incollection", "phdthesis", "mastersthesis", "techreport", "misc"} else "misc"
        fields: list[tuple[str, Any]] = [("author", " and ".join(record.get("authors", []))), ("title", record.get("title")), ("year", record.get("year"))]
        if entry_type == "article":
            fields.append(("journal", record.get("venue")))
        elif entry_type in {"inproceedings", "incollection"}:
            fields.append(("booktitle", record.get("venue")))
        fields.extend((field, record.get(field)) for field in ("volume", "pages", "publisher", "address", "edition", "isbn", "doi", "url", "note"))
        fields.append(("number", record.get("issue")))
        fields.extend((("editor", " and ".join(record.get("editors", []))), ("serieseditor", " and ".join(record.get("series_editors", []))), ("translator", " and ".join(record.get("translators", [])))))
        if record.get("arxiv"):
            fields.extend((("archiveprefix", "arXiv"), ("eprint", record.get("arxiv"))))
        body = ",\n".join(f"  {name} = {{{bibtex_escape(value)}}}" for name, value in fields if value)
        entries.append(f"@{entry_type}{{{key},\n{body}\n}}")
    return "\n\n".join(entries) + ("\n" if entries else "")


def render_ris(records: list[dict[str, Any]]) -> str:
    reverse_types = {"article": "JOUR", "inproceedings": "CPAPER", "incollection": "CHAP", "book": "BOOK", "phdthesis": "THES", "mastersthesis": "THES", "techreport": "RPRT"}
    chunks: list[str] = []
    for record in records:
        lines = [f"TY  - {reverse_types.get(record.get('entry_type'), 'GEN')}", f"ID  - {record['id']}"]
        lines.extend(f"AU  - {author}" for author in record.get("authors", []))
        lines.extend(f"A2  - {author}" for author in record.get("editors", []))
        lines.extend(f"A3  - {author}" for author in record.get("series_editors", []))
        lines.extend(f"A4  - {author}" for author in record.get("translators", []))
        if record.get("title"):
            lines.append(f"TI  - {record['title']}")
        if record.get("venue"):
            lines.append(f"T2  - {record['venue']}")
        if record.get("year"):
            lines.append(f"PY  - {record['year']}")
        for tag, field in (("VL", "volume"), ("IS", "issue"), ("DO", "doi"), ("UR", "url"), ("PB", "publisher"), ("CY", "address"), ("ET", "edition"), ("SN", "isbn")):
            if record.get(field):
                lines.append(f"{tag}  - {record[field]}")
        pages = str(record.get("pages", ""))
        if pages:
            parts = re.split(r"[-–—]", pages, maxsplit=1)
            lines.append(f"SP  - {parts[0]}")
            if len(parts) == 2:
                lines.append(f"EP  - {parts[1]}")
        if record.get("note"):
            lines.append(f"N1  - {record['note']}")
        if record.get("arxiv"):
            lines.append(f"N1  - arXiv:{record['arxiv']}")
        lines.append("ER  -")
        chunks.append("\n".join(lines))
    return "\n\n".join(chunks) + ("\n" if chunks else "")


def surname_initials(author: str) -> tuple[str, str]:
    author = author.strip()
    if "," in author:
        surname, given = author.split(",", 1)
    else:
        parts = author.split()
        if len(parts) == 1 or any(ord(char) > 127 for char in author):
            return author, ""
        surname, given = parts[-1], " ".join(parts[:-1])
    initials = "".join(part[0].upper() for part in re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]+", given) if part)
    return surname.strip(), initials


def format_author_list(record: dict[str, Any], style: str) -> str:
    authors = record.get("authors", [])
    if style == "apa7":
        formatted = []
        for author in authors:
            surname, initials = surname_initials(author)
            formatted.append(surname + (", " + ". ".join(initials) + "." if initials else ""))
        if len(formatted) > 20:
            return ", ".join(formatted[:19]) + ", ... " + formatted[-1]
        if len(formatted) > 1:
            return ", ".join(formatted[:-1]) + ", & " + formatted[-1]
        return "".join(formatted)
    formatted = []
    for author in authors[:3]:
        surname, initials = surname_initials(author)
        formatted.append((surname + (" " + initials if initials else "")).upper())
    if len(authors) > 3:
        formatted.append("et al.")
    return ", ".join(formatted)


def render_formatted(records: list[dict[str, Any]], style: str = "gbt7714") -> str:
    lines: list[str] = []
    for index, record in enumerate(records, 1):
        if style == "gbt7714" and record.get("preserve_raw") and record.get("raw"):
            raw_text = record["raw"]
            extras = []
            if record.get("url") and str(record["url"]).casefold() not in raw_text.casefold():
                extras.append(f"URL: {record['url']}")
            if record.get("doi") and clean_doi(record["doi"]) not in raw_text.casefold():
                extras.append(f"DOI: {clean_doi(record['doi'])}")
            if record.get("arxiv") and str(record["arxiv"]).casefold() not in raw_text.casefold():
                extras.append(f"arXiv: {record['arxiv']}")
            lines.append(f"[{index}] {raw_text}" + (" " + " ".join(extras) if extras else ""))
            continue
        if record.get("title_is_raw") and record.get("raw") and not record.get("title"):
            lines.append(f"[{index}] {record['raw']}")
            continue
        authors = format_author_list(record, style)
        title = record.get("title", "")
        year = record.get("year", "")
        venue = record.get("venue", "")
        doi = clean_doi(record.get("doi"))
        if style == "apa7":
            text = f"{authors} ({year}). {title}."
            if venue:
                text += f" {venue}"
                if record.get("volume"):
                    text += f", {record['volume']}"
                if record.get("issue"):
                    text += f"({record['issue']})"
                if record.get("pages"):
                    text += f", {record['pages']}"
                text += "."
            elif record.get("publisher"):
                text += f" {record['publisher']}."
            if doi:
                text += f" https://doi.org/{doi}"
            elif record.get("url"):
                text += f" {record['url']}"
        else:
            doc_type = {"article": "J", "inproceedings": "C", "incollection": "M", "book": "M", "phdthesis": "D", "mastersthesis": "D", "techreport": "R"}.get(record.get("entry_type"), "EB/OL")
            text = f"{authors}. {title}[{doc_type}]."
            if record.get("entry_type") == "inproceedings" and venue:
                text += f"//{venue}"
            elif venue:
                text += f" {venue}"
            if year:
                text += f", {year}"
            if record.get("volume"):
                text += f", {record['volume']}"
            if record.get("issue"):
                text += f"({record['issue']})"
            if record.get("pages"):
                text += f": {record['pages']}"
            if record.get("publisher") and record.get("entry_type") in {"book", "incollection", "phdthesis", "mastersthesis"}:
                text += f". {record.get('address') + ': ' if record.get('address') else ''}{record['publisher']}"
            text += "."
            if doi:
                text += f" DOI: {doi}."
            elif record.get("url"):
                text += f" {record['url']}."
        lines.append(text if style == "apa7" else f"[{index}] {text}")
    return "\n".join(lines) + ("\n" if lines else "")


def render_csl_json(records: list[dict[str, Any]]) -> str:
    items: list[dict[str, Any]] = []
    type_map = {"article": "article-journal", "inproceedings": "paper-conference", "incollection": "chapter", "book": "book", "phdthesis": "thesis", "mastersthesis": "thesis", "techreport": "report", "misc": "document"}
    def people(names: list[str]) -> list[dict[str, str]]:
        values = []
        for name in names:
            if "," in name:
                family, given = name.split(",", 1)
                values.append({"family": family.strip(), "given": given.strip()})
            else:
                parts = name.split()
                values.append({"family": parts[-1], "given": " ".join(parts[:-1])} if len(parts) > 1 and all(ord(char) < 128 for char in name) else {"literal": name})
        return values

    for record in records:
        item: dict[str, Any] = {
            "id": record.get("key") or record["id"], "type": type_map.get(record.get("entry_type"), "document"),
            "title": record.get("title", ""), "author": people(record.get("authors", [])),
            "editor": people(record.get("editors", [])), "translator": people(record.get("translators", [])),
            "container-title": record.get("venue", ""), "volume": record.get("volume", ""),
            "issue": record.get("issue", ""), "page": record.get("pages", ""), "DOI": record.get("doi", ""),
            "URL": record.get("url", ""), "publisher": record.get("publisher", ""),
            "publisher-place": record.get("address", ""), "edition": record.get("edition", ""),
            "ISBN": record.get("isbn", ""), "note": record.get("note", ""),
        }
        if record.get("year"):
            year = str(record["year"])
            item["issued"] = {"date-parts": [[int(year)]]} if re.fullmatch(r"\d{1,4}", year) else {"raw": year}
        if record.get("arxiv"):
            item["archive"] = "arXiv"
            item["archive_location"] = record["arxiv"]
        items.append({key: value for key, value in item.items() if value not in ("", [], {})})
    return json.dumps(items, ensure_ascii=False, indent=2) + "\n"


def render_records(records: list[dict[str, Any]], target: str) -> str:
    if target == "json":
        return json.dumps({"records": records}, ensure_ascii=False, indent=2) + "\n"
    if target == "bibtex":
        return render_bibtex(records)
    if target == "ris":
        return render_ris(records)
    if target == "csljson":
        return render_csl_json(records)
    if target in {"gbt7714", "apa7"}:
        return render_formatted(records, target)
    raise CitationError(f"Unsupported target format: {target}")


def replace_cite_keys(body: str, key_map: dict[str, str]) -> str:
    masked = mask_nonprose(body)
    replacements: list[tuple[int, int, str]] = []
    for match in CITE_COMMAND_RE.finditer(masked):
        keys = [key.strip() for key in match.group("keys").split(",") if key.strip()]
        new_keys = list(dict.fromkeys(key_map.get(key, key) for key in keys))
        start, end = match.span("keys")
        replacements.append((start, end, ",".join(new_keys)))
    for start, end, value in reversed(replacements):
        body = body[:start] + value + body[end:]
    return body


def revise_numeric(manuscript: str, records: list[dict[str, Any]], merge_exact: bool = True, renumber: bool = True, approved_pairs: set[frozenset[str]] | None = None, rejected_pairs: set[frozenset[str]] | None = None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    reference_headings = list(re.finditer(REFERENCE_HEADING_RE, manuscript))
    if len(reference_headings) > 1:
        raise CitationError("Multiple reference sections require explicit consolidation; automatic rewriting would risk deleting later content")
    body, heading, reference_text = split_reference_section(manuscript)
    if heading and ("citation-skill-chapter-boundary" in reference_text or re.search(r"(?im)^#{1,6}\s+", reference_text) or re.search(r"\\(?:chapter|appendix)\b", reference_text)):
        raise CitationError("Content after the reference section is ambiguous; consolidate one final bibliography before automatic rewriting")
    occurrences = extract_citations(body)
    number_to_original = {int(record["original_number"]): record["id"] for record in records if str(record.get("original_number", "")).isdigit()}
    missing = sorted({number for occurrence in occurrences for number in occurrence["numbers"] if number not in number_to_original})
    if missing:
        raise CitationError(f"Cannot renumber safely: citations lack reference entries {missing}")
    if len(number_to_original) != len([record for record in records if record.get("original_number") is not None]):
        raise CitationError("Cannot renumber safely: duplicate reference-list numbers")
    candidates = duplicate_candidates(records)
    merged, id_map, merge_log = merge_exact_records(records, candidates, merge_exact, approved_pairs, rejected_pairs)
    old_to_survivor = {number: id_map[record_id] for number, record_id in number_to_original.items()}
    cited_order = list(dict.fromkeys(old_to_survivor[number] for occurrence in occurrences for number in occurrence["numbers"]))
    remaining = [record["id"] for record in merged if record["id"] not in cited_order]
    remaining.sort(key=lambda record_id: min(int(record.get("original_number", 10**9)) for record in merged if record["id"] == record_id))
    order = cited_order + remaining if renumber else [record["id"] for record in sorted(merged, key=lambda item: int(item.get("original_number", 10**9)))]
    if renumber:
        new_number = {record_id: index for index, record_id in enumerate(order, 1)}
    else:
        new_number = {record["id"]: int(record.get("original_number", 0)) for record in merged}
    replacements: list[tuple[int, int, str]] = []
    for occurrence in occurrences:
        if not occurrence["kind"].startswith("numeric"):
            continue
        mapped = [new_number[old_to_survivor[number]] for number in occurrence["numbers"]]
        compressed = compress_numbers(mapped) if renumber else ",".join(str(number) for number in dict.fromkeys(mapped))
        marker = occurrence["marker"]
        if occurrence["kind"] == "numeric-bracket":
            replacement = f"[{compressed}]"
        elif occurrence["kind"] == "numeric-superscript":
            replacement = re.sub(r"(?<=<sup>).*(?=</sup>)", compressed, marker, flags=re.I)
        else:
            replacement = f"^{compressed}^"
        replacements.append((occurrence["start"], occurrence["end"], replacement))
    for start, end, replacement in sorted(replacements, reverse=True):
        body = body[:start] + replacement + body[end:]
    by_id = {record["id"]: record for record in merged}
    ordered_records = []
    for record_id in order:
        record = dict(by_id[record_id])
        record["original_number"] = new_number[record_id]
        ordered_records.append(record)
    if heading:
        manuscript = body + heading + render_formatted(ordered_records, "gbt7714")
    else:
        manuscript = body
    numbering_log = {"action": "renumber_first_appearance" if renumber else "preserve_numbers", "new_numbers": new_number, "uncited_records_retained": remaining}
    return manuscript, ordered_records, merge_log + [numbering_log], {"duplicate_candidates": candidates, "id_map": id_map}


def convert_records(records: list[dict[str, Any]], target: str) -> str:
    """Public conversion boundary used by the CLI and tests."""
    return render_records(records, target)
