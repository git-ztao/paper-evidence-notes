"""Reference import and conservative identity reconciliation (standard library)."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s<>\"{}]+", re.I)


def dig(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return Path(path).read_text(encoding="utf-8-sig")


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def clean(x):
    return " ".join(str(x or "").strip().split())


def norm(x):
    x = unicodedata.normalize("NFKC", clean(x)).casefold()
    return "".join(c for c in x if c.isalnum())


def doi(x):
    s = re.sub(r"^(?:(?:https?://)?(?:dx\.)?doi\.org/|doi:\s*)", "", unquote(clean(x)), flags=re.I)
    return s.casefold() if DOI_RE.fullmatch(s) else ""


def names(x):
    if isinstance(x, str):
        x = re.split(r"\s+and\s+|\s*[；;]\s*", x)
    if isinstance(x, dict):
        x = [x]
    out = []
    for a in x or []:
        if isinstance(a, dict):
            p = {k: clean(a.get(k)) for k in ("family", "given", "literal", "suffix") if clean(a.get(k))}
            if not p and a.get("name"):
                p = {"literal": clean(a["name"])}
        else:
            a = clean(a)
            if not a:
                continue
            if "," in a:
                seq = [s.strip() for s in a.split(",")]
                p = {"family": seq[0], "given": seq[-1]}
                if len(seq) == 3:
                    p["suffix"] = seq[1]
            else:
                # A freeform name may be a Chinese name or corporate author. Preserve it verbatim.
                p = {"literal": a}
        if p:
            out.append(p)
    return out


def year(x):
    if isinstance(x, dict):
        x = x.get("date-parts", [])
        x = x[0][0] if x and x[0] else ""
    m = re.search(r"(?<!\d)(?:1[5-9]\d{2}|20\d{2}|21\d{2})(?!\d)", str(x or ""))
    return m[0] if m else ""


TYPES = {"article": "article-journal", "journal-article": "article-journal", "jour": "article-journal",
         "jfull": "article-journal", "journal article": "article-journal", "book": "book", "chapter": "chapter",
         "incollection": "chapter", "chap": "chapter", "book chapter": "chapter", "inproceedings": "paper-conference",
         "proceedings-article": "paper-conference", "cpaper": "paper-conference", "conference paper": "paper-conference",
         "conference proceedings": "paper-conference", "posted-content": "preprint", "eprint": "preprint", "preprint": "preprint",
         "misc": "document", "gen": "document", "thes": "thesis", "thesis": "thesis", "phdthesis": "thesis",
         "mastersthesis": "thesis", "rprt": "report", "report": "report", "web": "webpage", "online": "webpage",
         "dataset": "dataset", "data": "dataset", "standard": "standard", "stat": "standard"}


def text_value(x):
    if isinstance(x, list):
        return clean(x[0]) if x else ""
    return clean(x) if not isinstance(x, dict) else ""


def record(raw, source, local_id):
    def pick(*ks):
        return next((v for k in ks if (v := raw.get(k)) not in (None, "", [])), "")
    raw_type = clean(pick("type", "entry_type", "ENTRYTYPE", "reference_type")).casefold()
    original_doi = text_value(pick("doi", "DOI"))
    authors = names(pick("authors", "author", "creator"))
    fields = dict(title=text_value(pick("title", "Title", "article_title")), authors=authors,
                  year=year(pick("year", "issued", "date", "published", "published-print", "published-online", "publication_year")),
                  type=TYPES.get(raw_type, raw_type or "document"),
                  container=text_value(pick("container", "container-title", "journal", "journal_name", "journaltitle", "booktitle", "venue", "source")),
                  volume=text_value(pick("volume")), issue=text_value(pick("issue", "number")),
                  pages=text_value(pick("pages", "page", "article-number")), doi=doi(original_doi),
                  url=text_value(pick("url", "URL")), publisher=text_value(pick("publisher", "institution", "school")),
                  language=text_value(pick("language", "langid")), edition=text_value(pick("edition")),
                  isbn=text_value(pick("isbn", "ISBN")), issn=text_value(pick("issn", "ISSN")))
    local_key = text_value(pick("id", "key", "citekey", "citation_key", "ref_id", "bibtex_key", "ID", "label", "index", "number_id")) or local_id
    return {**fields, "key": local_key, "origin": source,
            "input_doi": original_doi, "abstract": text_value(pick("abstract")), "raw": raw}


def parse_json(body):
    raw = json.loads(body)
    if isinstance(raw, dict):
        raw = raw.get("message", raw)
    if isinstance(raw, dict):
        for k in ("references", "records", "items", "entries", "bibliography", "works", "library"):
            if isinstance(raw.get(k), (list, dict)):
                raw = raw[k]
                break
    if isinstance(raw, dict) and "title" in raw:
        raw = [raw]
    elif isinstance(raw, dict):
        raw = [dict(v, id=v.get("id", k)) for k, v in raw.items() if isinstance(v, dict)]
    if not isinstance(raw, list) or not raw or not all(isinstance(x, dict) for x in raw):
        raise ValueError("bibliographic JSON is neither a record nor a list/dictionary of records")
    return [(row, f"record:{i}") for i, row in enumerate(raw, 1)]


def groups_from_tags(text, fields, segment, end, end_value=""):
    rows, row, loc, last = [], {}, None, None
    for n, line in enumerate(text.splitlines(), 1):
        match = segment.match(line)
        if not match:
            if last and line.strip():
                row[last][-1] += " " + line.strip()
            elif not line.strip():
                last = None
            continue
        tag, val = match.groups()
        if tag == end or tag == end_value and row:
            if row:
                rows.append((row, loc))
            row, loc, last = {}, None, None
            if tag == end:
                continue
        last = tag
        row.setdefault(tag, []).append(val.strip())
        loc = loc or n
    if row:
        rows.append((row, loc))
    out = []
    for row, loc in rows:
        v = lambda *keys: next((row[k][0] for k in keys if k in row), "")
        item = {field: v(*keys) for field, keys in fields.items()}
        authors = next((row[k] for k in ("AU", "A1", "%A", "%E") if k in row), [])
        if authors:
            item["authors"] = authors
        if "SP" in row:
            item["pages"] = row["SP"][0] + ("-" + row["EP"][0] if "EP" in row else "")
        item["import_tags"] = row
        if not item.get("id") and "AN" in row:
            item["id"] = row["AN"][0]
        if item.get("title"):
            out.append((item, f"line:{loc}"))
    if not out:
        raise ValueError("no complete tagged reference with a title")
    return out


RIS = {"type": ("TY",), "id": ("ID", "AN"), "title": ("TI", "T1", "CT"), "container": ("JO", "JF", "T2", "JA", "BT"),
       "year": ("PY", "Y1", "DA"), "doi": ("DO",), "url": ("UR",), "volume": ("VL",), "issue": ("IS",),
       "publisher": ("PB",), "abstract": ("AB", "N2"), "language": ("LA",), "isbn": ("SN",)}
ENW = {"type": ("%0",), "id": ("%F", "%M"), "title": ("%T",), "container": ("%J", "%B"),
       "year": ("%D",), "doi": ("%R",), "url": ("%U",), "volume": ("%V",), "issue": ("%N",),
       "pages": ("%P",), "publisher": ("%I",), "abstract": ("%X",), "language": ("%G",), "isbn": ("%@",)}


def parse_bib(text):
    # Balanced TeX groups, quotes and # concatenation, including custom string macros.
    # The source snapshot retains raw TeX; CSL simplification strips case-protection groups.
    months = "January February March April May June July August September October November December".split()
    macros = {m[:3].lower(): m for m in months}
    rows = []
    matches = list(re.finditer(r"(?m)^[ \t]*@([A-Za-z]+)\s*([({])", text))
    pos = 0
    for m in matches:
        if m.start() < pos:
            continue
        kind, op = m.groups()
        start, stack, quoted, esc = m.end(), [op], False, False
        for i in range(start, len(text)):
            c = text[i]
            if esc:
                esc = False
                continue
            if c == "\\":
                esc = True
                continue
            if c == '"' and len(stack) == 1:
                quoted = not quoted
            elif not quoted and c == "{":
                stack.append(c)
            elif not quoted and c in "})" and stack[-1] == {"}": "{", ")": "("}[c]:
                stack.pop()
                if not stack:
                    break
        else:
            raise ValueError(f"unclosed BibTeX entry near character {m.start()}")
        pos = i + 1
        data = text[start:i]
        kind = kind.casefold()
        if kind in {"comment", "preamble"}:
            continue
        if kind == "string":
            res = re.match(r"\s*(\w+)\s*=\s*(?:\{(.*)\}|\"(.*)\")\s*,?\s*$", data, re.S)
            if not res:
                raise ValueError("unsupported BibTeX @string; use explicit values or convert with pandoc -f biblatex -t csljson")
            macros[res[1].casefold()] = res[2] if res[2] is not None else res[3]
            continue
        key, sep, data = data.partition(",")
        if not sep or not key.strip():
            raise ValueError(f"malformed BibTeX entry near character {m.start()}")
        row = {"id": key.strip(), "type": kind}
        k = 0
        while k < len(data):
            if not data[k:].strip(" \t\n\r,"):
                break
            mt = re.match(r"[\s,]*([\w-]+)\s*=\s*", data[k:])
            if not mt:
                raise ValueError(f"malformed field in BibTeX key {key.strip()}")
            field = mt[1].casefold()
            k += mt.end()
            parts = []
            while k < len(data):
                while k < len(data) and data[k].isspace():
                    k += 1
                if k == len(data):
                    break
                if data[k] in '{"':
                    op, begin = data[k], k + 1
                    depth = 1 if op == "{" else 0
                    k, esc = begin, False
                    while k < len(data):
                        c = data[k]
                        if esc:
                            esc = False
                        elif c == "\\":
                            esc = True
                        elif c == "{":
                            depth += 1
                        elif c == "}":
                            depth -= 1
                            if op == "{" and depth == 0:
                                break
                        elif c == '"' and op == '"' and depth == 0:
                            break
                        k += 1
                    if k == len(data):
                        raise ValueError(f"unclosed value for BibTeX key {key.strip()}")
                    parts.append(data[begin:k]); k += 1
                else:
                    mm = re.match(r"[^\s,#]+", data[k:])
                    if not mm:
                        raise ValueError(f"empty or unsupported value for BibTeX key {key.strip()}")
                    value = mm[0]
                    if value.casefold() not in macros and not value.isdigit():
                        raise ValueError(f"undefined BibTeX macro {value} for {key.strip()}")
                    parts.append(macros.get(value.casefold(), value)); k += mm.end()
                while k < len(data) and data[k].isspace():
                    k += 1
                if k == len(data) or data[k] != "#":
                    break
                k += 1
            row[field] = "".join(parts)
            if k < len(data) and data[k] != ",":
                raise ValueError(f"missing BibTeX comma for {key.strip()}")
        rows.append((row, f"line:{text.count(chr(10), 0, m.start()) + 1}"))
    if not rows:
        raise ValueError("no BibTeX entries recognized; use one @record start per line")
    return rows


def load_library(spec):
    p = Path(spec["path"])
    label = spec.get("label", p.stem)
    fmt = str(spec.get("format") or p.suffix[1:]).casefold()
    t, checksum = read(p), dig(p)
    if fmt in {"json", "csljson"}:
        rows = parse_json(t)
    elif fmt in {"bib", "bibtex", "biblatex"}:
        rows = parse_bib(t)
    elif fmt == "ris":
        rows = groups_from_tags(t, RIS, re.compile(r"^([A-Z0-9]{2})\s*-\s*(.*)$"), "ER", "TY")
    elif fmt in {"enw", "endnote"}:
        rows = groups_from_tags(t, ENW, re.compile(r"^(%\S)\s+(.*)$"), "__END__", "%0")
    else:
        raise ValueError(f"unsupported bibliography format {fmt} for {p.name}; normalize to CSL JSON and keep provenance")
    records = []
    for index, (raw, loc) in enumerate(rows, 1):
        supplied_origins = raw.get("origins", raw.get("origin"))
        source = {"file": spec.get("source_name", str(p)), "locator": loc, "sha256": checksum, "library": label}
        if supplied_origins:
            source["prior_origin"] = supplied_origins
        rec = record(raw, source, f"record-{index}")
        rec["origin_id"] = f"{label}::{rec['key']}"
        records.append(rec)
    return records


def first_author(rec):
    a = rec["authors"][0] if rec["authors"] else {}
    literal = a.get("literal", "")
    if " " in literal.strip():
        literal = literal.strip().split()[-1]
    return norm(a.get("family") or literal)


def script(title):
    return "han" if re.search(r"[\u3400-\u9fff]", title) else "other"


def conflict(a, b):
    title_diff = a["title"] and b["title"] and norm(a["title"]) != norm(b["title"])
    same_script = script(a["title"]) == script(b["title"])
    different_author = first_author(a) and first_author(b) and first_author(a) != first_author(b)
    return bool(title_diff and same_script or different_author and same_script)


def duplicate_basis(a, b):
    if (a["type"] == "preprint") != (b["type"] == "preprint"):
        return None
    if a["doi"] and b["doi"]:
        if a["doi"] == b["doi"] and not conflict(a, b):
            return "identical normalized DOI without conflicting title or first author"
        return None
    if (a["title"] and norm(a["title"]) == norm(b["title"]) and first_author(a)
            and first_author(a) == first_author(b) and a["year"] and a["year"] == b["year"]
            and a["type"] == b["type"] and not (a["container"] and b["container"] and norm(a["container"]) != norm(b["container"]))):
        return "normalized full title + first author + year + type, no conflicting DOI or container"
    return None


def display(values):
    return "; ".join(a.get("literal") or " ".join(v for v in (a.get("family"), a.get("given"), a.get("suffix")) if v) for a in values)


def csl(rec):
    out = {"id": rec["canonical_key"], "type": rec["type"], "title": rec["title"]}
    if rec["authors"]:
        out["author"] = rec["authors"]
    if rec["year"]:
        out["issued"] = {"date-parts": [[int(rec["year"])]]}
    for from_key, to_key in (("container", "container-title"), ("volume", "volume"), ("issue", "issue"),
                             ("pages", "page"), ("doi", "DOI"), ("url", "URL"), ("publisher", "publisher"),
                             ("language", "language"), ("edition", "edition"), ("isbn", "ISBN"), ("issn", "ISSN")):
        if rec.get(from_key):
            out[to_key] = rec[from_key]
    if out["type"] == "preprint":
        out.update(type="manuscript", genre="preprint")
    if out["type"] == "document":
        out["type"] = "manuscript"
    return out


def render_ris(records):
    """Write a portable UTF-8 RIS library in the actual citation order."""
    types = {"article-journal":"JOUR", "paper-conference":"CPAPER", "chapter":"CHAP",
             "book":"BOOK", "thesis":"THES", "preprint":"UNPB", "report":"RPRT",
             "webpage":"WEB", "dataset":"DATA", "standard":"STAND"}
    lines = []
    def tag(key, value):
        if value:
            lines.append(f"{key}  - " + " ".join(str(value).splitlines()))
    for row in records:
        tag("TY", types.get(row["type"], "GEN"))
        tag("ID", row["citation_key"])
        tag("TI", row["title"])
        for person in row["authors"]:
            tag("AU", person.get("literal") or ", ".join(person[x] for x in ("family", "suffix", "given") if person.get(x)))
        for key, field in (("PY","year"), ("T2","container"), ("VL","volume"),
                           ("IS","issue"), ("DO","doi"), ("UR","url"), ("PB","publisher"),
                           ("LA","language"), ("ET","edition")):
            tag(key, row.get(field))
        tag("SN", row.get("isbn") or row.get("issn"))
        pages = re.split(r"[-–—]+", row.get("pages", ""), maxsplit=1)
        tag("SP", pages[0])
        if len(pages) == 2:
            tag("EP", pages[1])
        lines.extend(("ER  -", ""))
    return "\n".join(lines)
