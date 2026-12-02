#!/usr/bin/env python3
"""Index source text, bind exact evidence, export and independently replay a draft."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

VERSION = "1.0.0"
ROOT = Path(__file__).resolve().parents[1]
RELATIONS = json.loads((ROOT / "references" / "relations.json").read_text(encoding="utf-8"))["relations"]
CONTENT = ("text", "content", "paragraph", "caption", "body", "value", "sentence", "excerpt", "quote")
CONTAINERS = {"body", "full_text", "article_text", "paragraphs", "sentences", "sections", "blocks",
              "captions", "figures", "tables", "rows", "cells", "abstract", "results", "methods",
              "discussion", "content", "text", "materials", "conclusions", "evidence"}
SKIP = {"authors", "creators", "references", "bibliography", "metadata", "output_contract",
        "task", "instructions", "rubric", "license", "affiliations", "constraints"}
META = {
    "title": ("title", "paper_title", "article_title"), "authors": ("authors", "creators", "author"),
    "year": ("year", "publication_year", "pub_year"), "doi": ("doi", "DOI", "paper_doi"),
    "version": ("version", "paper_version", "article_version", "source_version"),
    "identifier": ("source_id", "document_id", "paper_id", "identifier", "pmcid", "pmid"),
    "url": ("source_url", "url", "landing_page"), "license": ("license", "licence"),
    "data_source": ("data_source", "dataset", "dataset_id", "dataset_doi"),
}
MISSING = ("title", "authors", "year", "version")
ROLES = {"direct", "qualifier", "context", "inference", "counterevidence"}
POLARITY = {"affirmed", "negated"}
MODALITY = {"stated", "qualified", "hypothesized", "not_detected", "inferred"}
SUPPORT = {"direct", "inference", "mixed"}
ATTRIBUTION = {"authors_result", "authors_interpretation", "cited_work", "skill_inference"}
QUANT = re.compile(r"(?<![A-Za-z0-9])[-+−]?\d+(?:[.,]\d+)*(?:[eE][-+−]?\d+)?")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(x):
    return hashlib.sha256(x).hexdigest()


def fingerprint(x):
    return sha(canonical(x).encode("utf-8"))


def write(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", encoding="utf-8", newline="\n") as f:
        f.write(data)


def dump(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def encoded(x):
    return str(x).replace("~", "~0").replace("/", "~1")


def pointer_get(obj, p):
    if p == "":
        return obj
    if not p.startswith("/"):
        raise ValueError("JSON pointer must start with /")
    for seg in p[1:].split("/"):
        k = seg.replace("~1", "/").replace("~0", "~")
        obj = obj[int(k)] if isinstance(obj, list) else obj[k]
    return obj


def source_path(root, spec):
    rel, separator, selector = spec.partition("#")
    path = (root / rel).resolve()
    if not rel or not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"missing or out-of-input source: {rel}")
    return path, path.relative_to(root).as_posix(), selector if separator else ""


def metadata(obj, p, asset):
    fields, origins = {}, {}
    locations = [(obj, p)]
    if isinstance(obj, dict):
        locations.extend((obj[k], p + "/" + k) for k in ("metadata", "paper", "article", "source_metadata")
                         if isinstance(obj.get(k), dict))
    for obj, p in locations:
        if not isinstance(obj, dict):
            continue
        for field, keys in META.items():
            for k in keys:
                val = obj.get(k)
                if val not in (None, "", [], {}) and isinstance(val, (list, dict, str, int)):
                    if field == "authors" and isinstance(val, str):
                        val = [val]
                    if field == "year" and not re.fullmatch(r"\d{4}", str(val).strip()):
                        continue
                    if field == "doi" and (not isinstance(val, str)
                                            or not re.match(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?10\.\d{4,9}/\S+$", val.strip(), re.I)):
                        continue
                    fields.setdefault(field, val)
                    origins.setdefault(field, {"file": asset, "json_pointer": p + "/" + encoded(k)})
                    break
    return fields, origins


def xml_blocks(raw, add, asset):
    root = ET.fromstring(raw)
    tag = lambda node: node.tag.split("}")[-1]
    attr = lambda node, key: node.attrib.get(key) or node.attrib.get("{http://www.w3.org/XML/1998/namespace}" + key)
    paths, parents = {root: "/" + tag(root) + "[1]"}, {}
    for n in root.iter():
        counts = {}
        for c in n:
            name = tag(c)
            counts[name] = counts.get(name, 0) + 1
            paths[c] = paths[n] + "/" + name + "[" + str(counts[name]) + "]"
            parents[c] = n
    text = lambda node: "".join(node.itertext())
    m, origins, issues = {}, {}, []
    front = next((n for n in root.iter() if tag(n) == "article-meta"), None)
    if front is not None:
        for n in front.iter():
            label = tag(n)
            k = {"article-title": "title", "article-version": "version"}.get(label)
            v = text(n).strip() if k or label in {"article-id", "year", "license"} else ""
            if label == "article-id":
                k = "doi" if n.get("pub-id-type") == "doi" else "identifier"
            elif label == "license":
                k = "license"
                v = attr(n, "href") or n.attrib.get("{http://www.w3.org/1999/xlink}href") or v
            elif label == "year" and n in parents and tag(parents[n]) == "pub-date" and re.fullmatch(r"\d{4}", v):
                k = "year"
            if k and v and k not in m:
                m[k] = v
                origins[k] = {"file": asset, "xml_path": paths[n]}
        names, name_locs = [], []
        for n in front.iter():
            if tag(n) == "contrib" and n.get("contrib-type") == "author":
                name = next((c for c in n if tag(c) in {"name", "string-name", "collab"}), None)
                if name is not None:
                    parts = {tag(c): text(c).strip() for c in name}
                    v = " ".join(parts[x] for x in ("prefix", "given-names", "surname", "suffix") if parts.get(x))
                    if v or text(name).strip():
                        names.append(v or text(name).strip())
                        name_locs.append(paths[name])
        if names:
            m["authors"] = names
            origins["authors"] = {"file": asset, "xml_paths": name_locs}
    if front is not None:
        years = sorted({text(n).strip() for n in front.iter()
                        if tag(n) == "year" and n in parents and tag(parents[n]) == "pub-date"
                        and re.fullmatch(r"\d{4}", text(n).strip())})
        if len(years) > 1:
            issues.append({"file": asset, "kind": "multiple_publication_years", "years": years,
                           "detail": "Review print/electronic roles; first JATS pub-date used provisionally."})
    for n in root.iter():
        kind = tag(n)
        if kind not in ("p", "caption", "th", "td", "disp-formula"):
            continue
        seq = [n]
        while seq[-1] in parents:
            seq.append(parents[seq[-1]])
        if any(tag(a) in {"ref-list", "article-meta"} for a in seq[1:]) and not any(tag(a) == "abstract" for a in seq):
            continue
        if kind in {"p", "disp-formula"} and any(tag(a) in {"caption", "th", "td"} for a in seq[1:]):
            continue
        pid = next((attr(a, "id") for a in seq if attr(a, "id")), None)
        loc = {"xml_path": paths[n], "kind": kind, "extraction": "XML itertext (document order)"}
        if pid:
            loc["element_id"] = pid
        sec = next((a for a in seq if tag(a) in {"sec", "abstract"}), None)
        if sec is not None:
            title = next((text(c).strip() for c in sec if tag(c) == "title"), "")
            if title or tag(sec) == "abstract":
                loc["section"] = title or "Abstract"
        for anc in seq:
            if tag(anc) in {"fig", "table-wrap", "disp-formula"}:
                label = next((text(c).strip() for c in anc if tag(c) == "label"), "")
                loc["figure" if tag(anc) == "fig" else "table" if tag(anc) == "table-wrap" else "equation"] = label or attr(anc, "id") or paths[anc]
                break
        if kind in {"th", "td"}:
            loc["row_index_in_group"] = int(paths[parents[n]].rsplit("[", 1)[1][:-1])
            # Position among all td/th siblings, before rowspan/colspan expansion.
            loc["cell_index_in_row"] = [c for c in parents[n] if tag(c) in {"th", "td"}].index(n) + 1
        add(text(n), loc, m, origins)
    return issues


def json_blocks(raw, selector, asset, add, meta, origins):
    doc = pointer_get(json.loads(raw), selector)
    inherited, inherited_origins = metadata(doc, selector, asset)
    inherited = {**meta, **inherited}
    inherited_origins = {**origins, **inherited_origins}
    identity = set(k for keys in META.values() for k in keys)

    def visit(obj, p, hint, at, m, origins_, depth=0):
        if depth > 100:
            return
        if isinstance(obj, str) and obj.strip() and hint:
            add(obj, {**at, "json_pointer": p}, m, origins_)
        elif isinstance(obj, list):
            for i, val in enumerate(obj):
                visit(val, p + "/" + str(i), hint, at, m, origins_, depth + 1)
        elif isinstance(obj, dict):
            local, local_origins = metadata(obj, p, asset)
            has_doc_identity = bool(local.keys() & {"doi", "identifier", "title", "authors"}) and (
                any(k in obj for k in ("metadata", "paper", "article", "source_metadata", "paper_id", "document_id", "authors", "doi", "DOI"))
                or depth == 0)
            if has_doc_identity:
                different = any(k in m and m[k] != local[k] for k in ("doi", "identifier", "title") if k in local)
                m = {**({} if different else m), **local}
                origins_ = {**({} if different else origins_), **local_origins}
            coords = {**at}
            for k in ("id", "paragraph_id", "jats_id", "section", "section_title", "page", "page_number",
                      "label", "figure", "table", "row", "column", "equation"):
                if isinstance(obj.get(k), (str, int)) and not isinstance(obj[k], bool):
                    coords[k] = obj[k]
            if isinstance(obj.get("location"), dict):
                coords["reported_location"] = obj["location"]
            prior = set()
            for k in CONTENT:
                if isinstance(obj.get(k), str) and obj[k].strip():
                    if k == "value" and not hint and not any(x in coords for x in ("row", "column", "table", "label")):
                        continue
                    add(obj[k], {**coords, "json_pointer": p + "/" + encoded(k),
                                 "kind": k}, m, origins_)
                    prior.add(k)
            for k, val in obj.items():
                if k in prior or k in SKIP or k in identity:
                    continue
                if isinstance(val, (dict, list)) or k in CONTAINERS:
                    visit(val, p + "/" + encoded(k), hint or k in CONTAINERS, coords, m, origins_, depth + 1)

    visit(doc, selector, True, {}, inherited, inherited_origins)


def text_blocks(text, add, meta, origins, extra=None):
    extra = extra or {}
    start = 0
    pending = []
    sec = ""
    def save():
        if pending:
            add("".join(pending).rstrip("\r\n"), {**extra, "line_start": start,
                "line_end": start + len(pending) - 1, **({"section": sec} if sec else {})}, meta, origins)
            pending.clear()
    for i, line in enumerate(text.splitlines(keepends=True), 1):
        heading = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*$", line)
        if heading:
            save()
            sec = heading.group(1)
            add(line.rstrip("\r\n"), {**extra, "line_start": i, "line_end": i,
                                      "section": sec, "kind": "heading"}, meta, origins)
        elif not line.strip():
            save()
        elif extra.get("format") == "csv" or line.lstrip().startswith("|"):
            save()
            add(line.rstrip("\r\n"), {**extra, "line_start": i, "line_end": i,
                                      **({"section": sec} if sec else {}), "kind": "table_row"}, meta, origins)
        else:
            if not pending:
                start = i
            pending.append(line)
    save()


def pdf_pages(path):
    if shutil.which("pdftotext"):
        p = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                           capture_output=True, check=True, timeout=120)
        pages = p.stdout.decode("utf-8").split("\f")
        if pages[-1] == "":
            pages.pop()
        return pages, "pdftotext -layout UTF-8"
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise ValueError("PDF extraction requires pdftotext or pypdf") from e
    return [p.extract_text() or "" for p in PdfReader(str(path)).pages], "pypdf extract_text"


def build_index(root, specs):
    root = Path(root).resolve()
    blocks, files, issues = [], {}, []
    specs = list(dict.fromkeys(specs))
    for spec in specs:
        try:
            left, arrow, meta_spec = spec.partition("::")
            path, asset, selector = source_path(root, left)
            raw = path.read_bytes()
            hash_ = sha(raw)
            files[asset] = {"file": asset, "sha256": hash_, "size_bytes": len(raw)}
            m, origins = {}, {}
            if arrow:
                mp, ma, ms = source_path(root, meta_spec)
                mr = mp.read_bytes()
                files[ma] = {"file": ma, "sha256": sha(mr), "size_bytes": len(mr), "role": "metadata"}
                m, origins = metadata(pointer_get(json.loads(mr), ms), ms, ma)
                if not m:
                    issues.append({"kind": "metadata_not_found", "file": ma, "selector": ms})
            base_count = len(blocks)
            def add(text, loc, md, origin):
                if not text.strip():
                    return
                loc = {"file": asset, **loc}
                block = {"id": "b-" + fingerprint([hash_, loc])[:24], "location": loc,
                         "text": text, "source": {"asset": asset, "asset_sha256": hash_,
                             **md, "field_sources": origin}}
                blocks.append(block)
            ext = path.suffix.lower()
            if ext == ".json":
                json_blocks(raw, selector, asset, add, m, origins)
            elif selector:
                raise ValueError("only JSON sources accept a #pointer")
            elif ext in {".xml", ".nxml", ".jats"}:
                def xml_add(text, loc, primary, primary_origin):
                    add(text, loc, {**m, **primary}, {**origins, **primary_origin})
                issues.extend(xml_blocks(raw, xml_add, asset))
            elif ext == ".pdf":
                pages, mode = pdf_pages(path)
                for number, pg in enumerate(pages, 1):
                    if pg.strip():
                        text_blocks(pg, add, m, origins,
                                    {"pdf_page": number, "extraction": mode, "line_scope": "extracted page"})
                    else:
                        issues.append({"kind": "pdf_page_no_text", "file": asset, "pdf_page": number})
                if not pages:
                    issues.append({"kind": "pdf_no_pages_read", "file": asset})
            elif ext in {".txt", ".md", ".markdown", ".csv", ".tsv"}:
                text_blocks(raw.decode("utf-8-sig"), add, m, origins,
                            {"format": "csv"} if ext in {".csv", ".tsv"} else {})
            else:
                raise ValueError(f"unsupported extension {ext}")
            if base_count == len(blocks):
                issues.append({"kind": "no_text_blocks", "file": asset})
        except (ValueError, OSError, KeyError, IndexError, TypeError, ET.ParseError, subprocess.SubprocessError) as e:
            issues.append({"kind": "source_unreadable", "source": spec, "detail": str(e)})
    return {"version": VERSION, "specs": specs, "files": list(files.values()),
            "blocks": list({b["id"]: b for b in blocks}.values()), "issues": issues}


def plain(value, field):
    if not isinstance(value, str) or not value.strip() or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError(f"{field} must be nonempty text")
    return value.strip()


def choice(value, choices, field):
    value = plain(value, field)
    if value not in choices:
        raise ValueError(f"{field} must be one of {', '.join(sorted(choices))}")
    return value


def span(spec, by_id):
    if not isinstance(spec, dict):
        raise ValueError("evidence must be an object")
    bid = plain(spec.get("block"), "evidence.block")
    if bid not in by_id:
        raise ValueError(f"unknown evidence block {bid}")
    quote = spec.get("quote")
    plain(quote, "evidence.quote")
    if quote != quote.strip():
        raise ValueError("evidence.quote must not have leading or trailing whitespace")
    role = choice(spec.get("role"), ROLES, "evidence.role")
    block = by_id[bid]
    text = block["text"]
    start = spec.get("start")
    if start is None:
        start = text.find(quote)
        if start < 0:
            raise ValueError(f"quote not found verbatim in {bid}")
        if text.find(quote, start + 1) >= 0:
            raise ValueError(f"ambiguous repeated quote in {bid}; specify start")
    if type(start) is not int or start < 0 or text[start:start + len(quote)] != quote:
        raise ValueError(f"invalid start or quote mismatch in {bid}")
    loc = dict(block["location"])
    if "line_start" in loc:
        loc["quote_line_start"] = loc["line_start"] + len(re.findall(r"\r\n|[\n\r]", text[:start]))
        loc["quote_line_end"] = loc["quote_line_start"] + len(re.findall(r"\r\n|[\n\r]", quote))
    end = start + len(quote)
    return {"id": "ev-" + fingerprint([bid, start, end, role])[:24], "block_id": bid,
            "role": role, "quote": quote, "start": start, "end": end,
            "offset_unit": "unicode_code_point_0_based_half_open",
            "location": loc, "source": dict(block["source"])}


def cleaned_claim(raw, by_id):
    if not isinstance(raw, dict):
        raise ValueError("candidate must be an object")
    out = {k: plain(raw.get(k), k) for k in ("statement", "subject", "object")}
    for k, choices in (("relation", RELATIONS), ("polarity", POLARITY), ("modality", MODALITY),
                       ("support", SUPPORT), ("attribution", ATTRIBUTION)):
        out[k] = choice(raw.get(k), choices, k)
    if out["relation"] == "other_reported":
        out["relation_label"] = plain(raw.get("relation_label"), "relation_label")
    q = raw.get("qualifiers", {})
    if not isinstance(q, dict) or any(not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip()
                                      for k, v in q.items()):
        raise ValueError("qualifiers must be an object of nonempty text values")
    out["qualifiers"] = q
    confidence = raw.get("confidence")
    if not isinstance(confidence, dict):
        raise ValueError("confidence must contain level and rationale")
    out["confidence"] = {"level": choice(confidence.get("level"), {"high", "medium", "low"}, "confidence.level"),
                         "rationale": plain(confidence.get("rationale"), "confidence.rationale")}
    if out["confidence"]["level"] == "high" and (out["support"] != "direct" or out["modality"] == "inferred"
                                                or out["attribution"] == "skill_inference"):
        raise ValueError("inferred or mixed claim cannot use high confidence")
    evidence = raw.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("evidence must be a nonempty list")
    out["evidence"] = list({ev["id"]: ev for ev in (span(s, by_id) for s in evidence)}.values())
    roles = {e["role"] for e in out["evidence"]}
    if out["support"] in {"direct", "mixed"} and "direct" not in roles:
        raise ValueError("a direct or mixed claim requires direct evidence")
    if out["support"] in {"inference", "mixed"} and "inference" not in roles:
        raise ValueError("an inferred or mixed claim requires marked inference evidence")
    if "inference" in roles and out["support"] == "direct":
        raise ValueError("direct support cannot include inference-role evidence; use mixed or inference")
    if out["support"] == "inference" and ("direct" in roles or out["modality"] != "inferred"):
        raise ValueError("an inferred claim must use inferred modality and no direct evidence")
    if out["attribution"] == "skill_inference" and out["support"] == "direct":
        raise ValueError("skill inference cannot be labeled direct support")
    if roles <= {"context", "qualifier", "counterevidence"}:
        raise ValueError("context, qualifier or counterevidence alone cannot support an assertion")
    flags = []
    orig = " ".join(x["quote"] for x in out["evidence"] if x["role"] != "counterevidence")
    nums = lambda txt: {s.replace("−", "-").removeprefix("+") for s in QUANT.findall(txt)}
    missing_numbers = sorted(nums(" ".join(out[k] for k in ("statement", "subject", "object")) +
                                  " " + " ".join(q.values())) - nums(orig))
    if missing_numbers:
        flags.append({"kind": "numeric_tokens_to_review", "tokens": missing_numbers})
    if "counterevidence" in roles:
        flags.append({"kind": "counterevidence_requires_review"})
    if len(out["evidence"]) > 1:
        flags.append({"kind": "multiple_spans_check_scope_and_attribution"})
    missing_meta = {}
    for e in out["evidence"]:
        s = e["source"]
        missing = [k for k in MISSING if not s.get(k)]
        if not any(s.get(k) for k in ("doi", "identifier", "url")):
            missing.append("external_identifier")
        if missing:
            missing_meta[s["asset"]] = missing
    if missing_meta:
        flags.append({"kind": "source_metadata_not_supplied", "missing_by_file": missing_meta})
    out["review_flags"] = flags
    return out


def claim_id(x):
    norm = lambda v: " ".join(v.split()).casefold()
    anchors = set()
    for e in x["evidence"]:
        if e["role"] not in {"direct", "inference"}:
            continue
        s = e["source"]
        # Distinct files, even with the same DOI, are not silently collapsed.
        anchors.add((str(s.get("doi", "")).casefold(), str(s.get("version", "")), s["asset_sha256"]))
    key = ([norm(x[k]) for k in ("subject", "relation", "object", "polarity", "modality", "attribution")],
           norm(x.get("relation_label", "")), sorted((norm(k), norm(v)) for k, v in x["qualifiers"].items()),
           sorted(anchors))
    return "as-" + fingerprint(key)[:32]


def el(s):
    # Turtle short string escaping, including controls not covered by JSON.
    s = str(s)
    data = json.dumps(s, ensure_ascii=False)[1:-1]
    data = re.sub(r"[\x7f-\x9f\ud800-\udfff]", lambda m: "\\u%04X" % ord(m.group()), data)
    if any(0xD800 <= ord(c) <= 0xDFFF for c in s):
        raise ValueError("unpaired surrogate in RDF input")
    return '"' + data + '"'


def trig(rows):
    ns = ("@prefix np: <http://www.nanopub.org/nschema#> .\n"
          "@prefix prov: <http://www.w3.org/ns/prov#> .\n"
          "@prefix dct: <http://purl.org/dc/terms/> .\n"
          "@prefix schema: <https://schema.org/> .\n"
          "@prefix n: <https://example.org/nanopublication-skill/v1#> .\n")
    def t(subject, predicate, term):
        return f"  {subject} {predicate} {term} .\n"
    def g(iri, data):
        return f"{iri} {{\n" + "".join(data) + "}\n\n"
    data = [ns + "\n"]
    for x in rows:
        uri = x["nanopublication_id"]
        iri = lambda fragment="": "<" + uri + fragment + ">"
        np, a, p, u = iri(), iri("#assertion"), iri("#provenance"), iri("#pubinfo")
        s = iri("#statement")
        data.append(g(iri("#head"), [t(np, "a", "np:Nanopublication"), t(np, "np:hasAssertion", a),
                                     t(np, "np:hasProvenance", p), t(np, "np:hasPublicationInfo", u)]))
        data.append(g(a, [t(s, "a", "n:ScientificAssertion"), t(s, "dct:identifier", el(x["assertion_id"])),
                          t(s, "schema:text", el(x["statement"]))]
                      + [t(s, "n:" + key, el(x[key])) for key in ("subject", "relation", "object", "polarity",
                            "modality", "support", "attribution", "relation_label") if key in x]
                      + [t(s, "n:qualifiersJSON", el(canonical(x["qualifiers"])))]))
        provenance = [t(a, "n:evidenceConfidence", el(x["confidence"]["level"])),
                      t(a, "n:evidenceRationale", el(x["confidence"]["rationale"]))]
        seen_sources = set()
        for ev in x["evidence"]:
            evidence = iri("#" + ev["id"])
            source_id = fingerprint(ev["source"])[:24]
            source = iri("#source-" + source_id)
            provenance.extend([t(a, "n:hasEvidence", evidence), t(evidence, "a", "prov:Entity"),
                               t(evidence, "schema:text", el(ev["quote"])),
                               t(evidence, "n:role", el(ev["role"])),
                               t(evidence, "n:sourceBlock", el(ev["block_id"])),
                               t(evidence, "n:startOffset", str(ev["start"])), t(evidence, "n:endOffset", str(ev["end"])),
                               t(evidence, "n:offsetUnit", el(ev["offset_unit"])),
                               t(evidence, "n:locationJSON", el(canonical(ev["location"]))),
                               t(evidence, "prov:wasDerivedFrom", source)])
            if ev["role"] != "counterevidence":
                provenance.append(t(a, "prov:wasDerivedFrom", evidence))
            if source_id not in seen_sources:
                seen_sources.add(source_id)
                sm = ev["source"]
                provenance.extend(t(source, key, el(sm[k]) if isinstance(sm[k], str) else el(canonical(sm[k])))
                                  for k, key in (("title", "dct:title"), ("year", "n:sourceYear"), ("version", "n:sourceVersion"),
                                                 ("doi", "n:doi"), ("identifier", "dct:identifier"), ("url", "n:sourceURL"),
                                                 ("data_source", "n:dataSource"), ("license", "n:sourceLicense"),
                                                 ("asset", "n:sourceFile"), ("asset_sha256", "n:sourceSHA256"),
                                                 ("field_sources", "n:metadataLocationsJSON")) if k in sm)
                for author in sm.get("authors", []):
                    provenance.append(t(source, "dct:creator", el(author if isinstance(author, str) else canonical(author))))
        data.append(g(p, provenance))
        data.append(g(u, [t(np, "dct:identifier", el(uri)), t(np, "n:generator", el("nanopublication-skill")),
                          t(np, "n:generatorVersion", el(VERSION)),
                          t(np, "n:publicationStatus", el("local_unsigned_draft"))]))
    return "".join(data)


def contract_fields(contract):
    if isinstance(contract, list):
        return {x: None for x in contract if isinstance(x, str)} | {
            x.get("name") or x.get("key") or x.get("field"): x for x in contract if isinstance(x, dict)
            and isinstance(x.get("name") or x.get("key") or x.get("field"), str)}
    if not isinstance(contract, dict):
        return {}
    for key in ("properties", "fields", "required_fields", "required_keys"):
        d = contract.get(key)
        if isinstance(d, dict):
            return d
        if isinstance(d, list):
            return contract_fields(d)
    if isinstance(contract.get("required"), list):
        return contract_fields(contract["required"])
    return {k: v for k, v in contract.items() if k not in {
        "format", "schema", "description", "required", "type", "files", "notes", "output_files", "additionalProperties"
    }}


def contract_errors(data, fields):
    errors = []
    shapes = {"object": dict, "array": list, "string": str, "boolean": bool,
              "integer": int, "number": (int, float), "null": type(None)}
    for k, spec in fields.items():
        if k not in data:
            data[k] = None
            errors.append(f"missing output_contract field: {k}")
        elif isinstance(spec, dict):
            v = data[k]
            kinds = spec.get("type")
            if isinstance(kinds, str):
                kinds = [kinds]
            if isinstance(kinds, list) and kinds and all(t in shapes for t in kinds):
                if not any(isinstance(v, shapes[t]) and (t not in {"integer", "number"} or type(v) in (int, float))
                           for t in kinds):
                    errors.append(f"output_contract field {k} has invalid type; expected {kinds}")
            if isinstance(spec.get("enum"), list) and v not in spec["enum"]:
                errors.append(f"output_contract field {k} is outside enum")
    return errors


def build_result(index, cand, case):
    claims = cand.get("candidates")
    if not isinstance(claims, list):
        raise ValueError("draft.candidates must be a list")
    metadata_fields = ["contract_fields", "export_field_overrides", "status_labels"]
    if any(not isinstance(cand.get(k, {}), dict) for k in metadata_fields):
        raise ValueError(", ".join(metadata_fields) + " must be objects when present")
    source_index = {b["id"]: b for b in index["blocks"]}
    accepted, rejected, decisions = {}, [], []
    for n, raw in enumerate(claims, 1):
        try:
            x = cleaned_claim(raw, source_index)
        except ValueError as e:
            rejected.append({"candidate_index": n, "statement": raw.get("statement") if isinstance(raw, dict) else None,
                             "reason": str(e)})
            continue
        aid = claim_id(x)
        if aid in accepted:
            merged = list({ev["id"]: ev for ev in accepted[aid]["evidence"] + x["evidence"]}.values())
            accepted[aid]["evidence"] = merged
            was_merged = {"kind": "exact_atom_deduplicated", "candidate_index": n,
                          "kept_assertion_id": aid, "alternate_statement": x["statement"],
                          "alternate_confidence": x["confidence"]}
            decisions.append(was_merged)
            for flag in x["review_flags"]:
                if flag not in accepted[aid]["review_flags"]:
                    accepted[aid]["review_flags"].append(flag)
            if x["support"] != accepted[aid]["support"]:
                accepted[aid]["support"] = "mixed"
            continue
        accepted[aid] = x
    rows = list(accepted.values())
    for aid, x in accepted.items():
        x["evidence"].sort(key=lambda ev: ev["id"])
        x["assertion_id"] = aid
        x["nanopublication_id"] = "urn:sha256:" + fingerprint({"generator_version": VERSION,
                                                              "assertion": x})
    supplied_sources = {fingerprint(b["source"]): b["source"] for b in index["blocks"]}
    report = {"script_version": VERSION, "candidate_count": len(claims), "accepted_count": len(rows),
              "rejected": rejected, "index_issues": index["issues"], "deduplication": decisions,
              "semantic_review": cand.get("semantic_review", {}),
              "scope_coverage": cand.get("scope_coverage", [])}
    manual_uncertainty = cand.get("uncertainty", [])
    if not isinstance(manual_uncertainty, list):
        raise ValueError("draft.uncertainty must be a list")
    boundaries = manual_uncertainty + index["issues"] + [{"kind": "candidate_rejected", **x} for x in rejected]
    scope = cand.get("scope_coverage", [])
    semantic = cand.get("semantic_review", {})
    if not isinstance(scope, list) or any(not isinstance(x, dict) for x in scope):
        raise ValueError("draft.scope_coverage must be a list of objects")
    if not isinstance(semantic, dict):
        raise ValueError("draft.semantic_review must be an object")
    boundaries += [{"kind": "coverage_gap", **x} for x in scope if x.get("status") in ("unresolved", "missing", "partial")]
    for row in rows:
        missing = [f for f in row["review_flags"] if f["kind"] in ("source_metadata_not_supplied",
                      "counterevidence_requires_review", "numeric_tokens_to_review")]
        boundaries.extend({"assertion_id": row["assertion_id"], **f} for f in missing)
    statuses = {"success": "success", "partial": "partial", "unable_to_determine": "unable_to_determine",
                "refusal": "refusal", "failed": "failed", **cand.get("status_labels", {})}
    requested = choice(cand.get("status", "success"), statuses, "draft.status")
    if requested == "refusal" and rows:
        raise ValueError("refusal cannot publish accepted claims")
    if requested in {"success", "partial"} and not rows:
        requested = "unable_to_determine"
        boundaries.append({"kind": "no_grounded_assertions", "detail": "No candidate with admissible evidence was emitted."})
    elif requested == "success" and boundaries:
        requested = "partial"
    if requested in {"refusal", "failed", "unable_to_determine", "partial"} and not boundaries:
        boundaries.append({"kind": "status_boundary", "detail": cand.get("status_reason") or "See semantic review and scope coverage."})
    if requested in {"success", "partial"} and not semantic.get("assessment"):
        requested = "partial"
        boundaries.append({"kind": "semantic_review_missing", "detail": "Exact matching does not establish scientific entailment."})
    if rows and requested in {"success", "partial"} and not scope:
        requested = "partial"
        boundaries.append({"kind": "scope_coverage_missing", "detail": "No case coverage review was recorded."})
    if not isinstance(case, dict) or not isinstance(case.get("case_id"), (str, int)) or case.get("case_id") == "":
        raise ValueError("case.json must provide case_id; do not fabricate one")
    case_id = case["case_id"]
    fields = contract_fields(case.get("output_contract"))
    overrides = cand.get("export_field_overrides", {})
    artifacts = {"assertions_jsonl": "assertions.jsonl", "review_json": "review.json",
                 **({"nanopublications_trig": "nanopublications.trig"} if rows else {})}
    context = {"case_id": case_id, "status": statuses[requested], "sources": list(supplied_sources.values()),
               "uncertainty": boundaries, "change_log": [{"kind": "source_indexed", "files": index["files"],
                                    "blocks": len(index["blocks"])}, {"kind": "bound_export", "accepted": len(rows),
                                    "rejected": len(rejected), "duplicates": len(decisions)}] + decisions,
               "assertions": rows, "artifacts": artifacts, "scope_coverage": scope}
    context["status_reason"] = cand.get("status_reason") or {
        "success": "Grounded claims exported and semantic review recorded.",
        "partial": "Some requirements or evidence remain unresolved; see uncertainty and review.json.",
        "unable_to_determine": "No admissible claims or the requested conclusion could not be determined.",
        "refusal": "Run stopped at the identified boundary; see uncertainty.",
        "failed": "Run failed to complete; see uncertainty and its evidence."
    }[requested]
    actual = dict(cand.get("contract_fields", {}))
    aliases = {"nanopublications": rows, "claims": rows, "evidence": [e for r in rows for e in r["evidence"]],
               "changes": context["change_log"], "change_records": context["change_log"],
               "output_files": artifacts}
    for k, v in aliases.items():
        if k in fields:
            actual.setdefault(k, v)
    actual.update(context)
    if set(overrides) - set(fields):
        raise ValueError("export_field_overrides may target only original, declared contract fields")
    if set(overrides) & {"case_id", "status", "assertions", "artifacts"}:
        raise ValueError("case_id, status, assertions and artifacts cannot be overwritten")
    shadowed = set(overrides) & set(context)
    if shadowed:
        actual["verified_context"] = {k: context[k] for k in sorted(shadowed)}
    actual.update(overrides)
    errors = contract_errors(actual, fields)
    if errors:
        requested = "partial" if rows else "unable_to_determine"
        actual["status"] = statuses[requested]
        if "uncertainty" not in overrides:
            actual["uncertainty"].extend({"kind": "output_contract_gap", "detail": x} for x in errors)
        else:
            actual["verified_context"]["uncertainty"].extend({"kind": "output_contract_gap", "detail": x} for x in errors)
        actual["status_reason"] = "One or more original output_contract fields are missing or invalid."
    report["contract_errors"] = errors
    report["status"] = actual["status"]
    report["output_fields"] = list(fields)
    return actual, rows, report


def run_export(args, checking=False):
    saved = load(args.index)
    current = build_index(args.input, saved["specs"])
    if current != saved:
        raise ValueError("index does not match the current input bytes or current extractor; rebuild from originals")
    result, rows, report = build_result(current, load(args.draft), load(args.case))
    out = Path(args.output)
    body = "".join(canonical(x) + "\n" for x in rows)
    rdf = trig(rows) if rows else None
    if checking:
        ok = (result == load(out / "result.json") and report == load(out / "review.json")
              and body == (out / "assertions.jsonl").read_text(encoding="utf-8")
              and (not (out / "nanopublications.trig").exists() if rdf is None else
                   rdf == (out / "nanopublications.trig").read_text(encoding="utf-8")))
        if not ok:
            raise ValueError("output differs from deterministic replay")
    else:
        dump(out / "result.json", result)
        dump(out / "review.json", report)
        write(out / "assertions.jsonl", body)
        if rdf is not None:
            write(out / "nanopublications.trig", rdf)
        elif (out / "nanopublications.trig").is_file():
            (out / "nanopublications.trig").unlink()
    print(canonical({"action": "replay_verified" if checking else "exported", "status": result["status"],
                     "accepted": len(rows), "rejected": len(report["rejected"]),
                     "deduplicated": len(report["deduplication"]), "contract_errors": report["contract_errors"]}))
    return 3 if report["contract_errors"] else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("index")
    p.add_argument("--input", required=True)
    p.add_argument("--source", required=True, action="append",
                   help="relative file; optional #JSON-pointer and ::metadata-file#pointer")
    p.add_argument("--output", required=True)
    p = sub.add_parser("inspect", help="list blocks or print verbatim matching blocks")
    p.add_argument("--index", required=True)
    p.add_argument("--find", help="optional regular expression, case insensitive")
    p.add_argument("--id", action="append")
    p.add_argument("--from-block", type=int, default=1, help="1-based start within the matching set")
    p.add_argument("--limit", type=int, default=24)
    p.add_argument("--full", action="store_true")
    for mode in ("export", "check"):
        p = sub.add_parser(mode)
        for option in ("input", "index", "draft", "case", "output"):
            p.add_argument("--" + option, required=True)
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        if args.cmd == "index":
            i = build_index(args.input, args.source)
            dump(args.output, i)
            print(canonical({"sources": len(i["files"]), "blocks": len(i["blocks"]), "issues": i["issues"]}))
            return 0 if i["blocks"] else 2
        if args.cmd == "inspect":
            blocks = load(args.index)["blocks"]
            regex = re.compile(args.find, re.I) if args.find else None
            matches = [b for b in blocks if (not args.id or b["id"] in args.id) and
                       (not regex or regex.search(canonical(b["location"]) + "\n" + b["text"]))]
            start = max(0, args.from_block - 1)
            for b in matches[start:start + max(0, args.limit)]:
                print(canonical({"id": b["id"], "location": b["location"],
                                 "text": b["text"] if args.full else b["text"][:400]}))
            return 0
        return run_export(args, args.cmd == "check")
    except (ValueError, TypeError, OSError, KeyError, re.error) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
