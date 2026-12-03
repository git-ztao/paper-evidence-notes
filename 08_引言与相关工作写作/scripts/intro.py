#!/usr/bin/env python3
"""Render and audit an editable introduction from evidence-backed claim units."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


VERSION = "1.1.0"
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}\Z")
NUMBER = re.compile(r"(?<![\d.,])(?P<value>[+−-]?\d+(?:[.,]\d+)*)(?!\d)(?:[ \t]*(?P<unit>dB|ms|Hz|kHz|MHz|GHz|GB|MB|kg|mg|µm|μm|mm|cm|km|%|°C)(?![A-Za-z]))?", re.I)
ABBREV = re.compile(r"\b(?:e\.g|i\.e|et al|Fig|Figs|Eq|Eqs|Dr|Prof|vs|Sec|pp|No)\.", re.I)


def numbers(text):
    return {(m["value"].replace("−", "-").lstrip("+"), (m["unit"] or "").casefold().replace("μ", "µ"))
            for m in NUMBER.finditer(text)}


def year_suffix(index):
    letters = ""
    while True:
        index, rem = divmod(index, 26)
        letters = chr(97 + rem) + letters
        if index == 0:
            return letters
        index -= 1
DOI = re.compile(r"^10\.\d{4,9}/\S+$", re.I)
ROLES = ("background", "related", "gap", "contribution")
EVIDENCE_TYPES = {"context", "target", "method", "result", "limitation", "condition", "figure", "table", "metadata"}
BREAKS = re.compile(r"(?<=[.!?])\s+(?=[A-Z])|(?<=[。！？])(?=\S)")
TYPES = {"array": list, "object": dict, "string": str, "integer": int,
         "number": (int, float), "boolean": bool, "null": type(None)}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def path_in(root, name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("missing relative source path")
    path = (root / name).resolve()
    if not path.is_relative_to(root) or Path(name).is_absolute():
        raise ValueError("source path must stay inside the chosen root")
    return path


def items(value):
    return value if isinstance(value, list) else []


def s(value):
    return value.strip() if isinstance(value, str) else ""


def normalized_name(value):
    return " ".join(s(value).split())


def pointer(value, ptr):
    if ptr == "":
        return value
    if not isinstance(ptr, str) or not ptr.startswith("/"):
        raise ValueError("invalid JSON pointer")
    for part in ptr[1:].split("/"):
        token = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict):
            value = value[token]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", token):
            value = value[int(token)]
        else:
            raise ValueError("invalid JSON pointer target")
    return value


class Audit:
    def __init__(self, root, plan):
        self.root = root
        self.plan = plan
        self.notes = []
        self.sources = {}
        self.anchors = {}
        self.groups = {}
        self.cache = {}
        self.units = []

    def note(self, code, where, reason):
        self.notes.append({"code": code, "target": where, "reason": reason})

    def load_source(self, path):
        if path not in self.cache:
            raw = path.read_bytes()
            self.cache[path] = raw, raw.decode("utf-8-sig")
        return self.cache[path]

    def register_sources(self):
        for src in items(self.plan.get("sources")):
            if not isinstance(src, dict):
                self.note("SOURCE_SHAPE", "sources", "Each source must be an object.")
                continue
            sid, kind = s(src.get("id")), src.get("kind")
            if not KEY.fullmatch(sid) or sid in self.sources or kind not in ("reference", "study"):
                self.note("SOURCE_ID", sid, "Use a unique id and kind reference or study.")
                continue
            try:
                # PDF/DOCX originals are identified separately. The anchor file is a UTF-8 extraction.
                path = path_in(self.root, src.get("file"))
                raw, _ = self.load_source(path)
                parent = src.get("original_file")
                original_hash = None
                if parent:
                    original_hash = hashlib.sha256(path_in(self.root, parent).read_bytes()).hexdigest()
                doi = s(src.get("doi"))
                doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.I)
                if doi and not DOI.fullmatch(doi):
                    self.note("DOI_FORMAT", sid, "DOI form is invalid; do not print it.")
                    doi = ""
                self.sources[sid] = {**src, "id": sid, "doi": doi,
                                     "sha256": hashlib.sha256(raw).hexdigest(),
                                     "original_sha256": original_hash}
            except (ValueError, OSError) as exc:
                self.note("SOURCE_READ", sid, str(exc))
        if not self.sources:
            self.note("NO_SOURCES", "sources", "No usable source registered.")

    def register_anchors(self):
        for a in items(self.plan.get("anchors")):
            if not isinstance(a, dict):
                self.note("ANCHOR_SHAPE", "anchors", "Each anchor must be an object.")
                continue
            aid, sid, quote = s(a.get("id")), s(a.get("source")), a.get("quote")
            if (not KEY.fullmatch(aid) or aid in self.anchors or sid not in self.sources
                    or not isinstance(quote, str) or not quote.strip() or s(a.get("type")) not in EVIDENCE_TYPES):
                self.note("ANCHOR_FIELDS", aid, "Use a unique id, registered source, quote and recognized type.")
                continue
            src = self.sources[sid]
            try:
                anchor_file = a.get("file", src["file"])
                if anchor_file != src["file"] and a["type"] != "metadata":
                    raise ValueError("an alternate file is reserved for the bibliographic record")
                raw, txt = self.load_source(path_in(self.root, anchor_file))
                if src.get("original_file") and not s(a.get("original_locator")):
                    if anchor_file == src["file"]:
                        raise ValueError("extracted source requires physical page or structured original locus")
                if "pointer" in a:
                    locus = pointer(json.loads(txt), a["pointer"])
                    if not isinstance(locus, str):
                        locus = json.dumps(locus, ensure_ascii=False, separators=(",", ":"))
                else:
                    begin, end = a.get("line_start"), a.get("line_end", a.get("line_start"))
                    ls = txt.splitlines()
                    if type(begin) is not int or type(end) is not int or not 1 <= begin <= end <= len(ls):
                        raise ValueError("line range must be 1-based and inside the file")
                    locus = "\n".join(ls[begin - 1:end])
                if locus.count(quote) != 1:
                    raise ValueError("quote must occur exactly once in the declared locator")
                self.anchors[aid] = {**a, "file": anchor_file, "source_sha256": hashlib.sha256(raw).hexdigest(),
                                     "offset_in_locator": locus.index(quote)}
            except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
                self.note("ANCHOR_MISMATCH", aid, str(exc))

    def register_groups(self):
        for g in items(self.plan.get("themes")):
            if not isinstance(g, dict):
                self.note("THEME_SHAPE", "themes", "Each theme must be an object.")
                continue
            gid = s(g.get("id"))
            refs = list(dict.fromkeys(x for x in items(g.get("references")) if isinstance(x, str)))
            if (not KEY.fullmatch(gid) or gid in self.groups or not s(g.get("label"))
                    or not s(g.get("dimension")) or not s(g.get("rationale"))):
                self.note("THEME_FIELDS", gid, "Provide a unique id, label, shared comparison dimension and rationale.")
                continue
            if not refs or any(r not in self.sources or self.sources[r]["kind"] != "reference" for r in refs):
                self.note("THEME_REFERENCES", gid, "Theme must use registered literature.")
                continue
            self.groups[gid] = {**g, "references": refs}

    def metadata(self, sid):
        src = self.sources[sid]
        anchors = [self.anchors[x]["quote"] for x in items(src.get("metadata_anchors"))
                   if isinstance(x, str) and x in self.anchors and self.anchors[x]["source"] == sid
                   and self.anchors[x]["type"] == "metadata"]
        joined = normalized_name(" ".join(anchors)).casefold()
        authors = [normalized_name(a) for a in items(src.get("authors"))]
        title, venue, doi = s(src.get("title")), s(src.get("venue")), s(src.get("doi"))
        year = str(src.get("year") or "")
        needed = [*authors, title, venue, year]
        if doi:
            needed.append(doi)
        tag = s(src.get("author_label"))
        first_author = authors[0] if authors else ""
        valid_tag = (not tag or tag == ", ".join(authors) or
                     any(tag.casefold() in {word.casefold(), (word + " et al.").casefold()}
                         for word in re.findall(r"[\w’'−-]+", first_author)))
        return (bool(authors) and all(needed) and bool(re.fullmatch(r"\d{4}", year)) and valid_tag
                and all(normalized_name(x).casefold() in joined for x in needed))

    def register_units(self):
        seen = set()
        for unit in items(self.plan.get("units")):
            if not isinstance(unit, dict):
                self.note("UNIT_SHAPE", "units", "Each unit must be an object.")
                continue
            uid, role, prose = s(unit.get("id")), unit.get("role"), s(unit.get("text"))
            before = len(self.notes)
            if not KEY.fullmatch(uid) or uid in seen or role not in ROLES or not prose or "\n" in prose:
                self.note("UNIT_FIELDS", uid, "Use a distinct id, role and one editable prose unit without newlines.")
                continue
            seen.add(uid)
            if BREAKS.search(ABBREV.sub(lambda m: m[0][:-1] + "@", prose)):
                self.note("UNIT_GRANULARITY", uid, "Separate independent sentences into separately cited units.")
            aid = items(unit.get("evidence"))
            if not aid or any(not isinstance(x, str) or x not in self.anchors for x in aid):
                self.note("UNVERIFIED_ANCHOR", uid, "One or more evidence anchors could not be resolved.")
                continue
            anchor_ids = list(dict.fromkeys(aid))
            anchors = [self.anchors[x] for x in anchor_ids]
            substantive = [a for a in anchors if a["type"] != "metadata"]
            refids = list(dict.fromkeys(a["source"] for a in substantive
                                       if self.sources[a["source"]]["kind"] == "reference"))
            study = [a for a in substantive if self.sources[a["source"]]["kind"] == "study"]
            explicit = items(unit.get("citations"))
            if (any(not isinstance(x, str) for x in explicit) or set(explicit) != set(refids)
                    or len(explicit) != len(refids)):
                self.note("CITATION_BINDING", uid, "Citations must equal the distinct literature sources supplying substantive evidence.")
            for ref in refids:
                if not self.metadata(ref):
                    self.note("METADATA_MISSING", uid, f"Unchecked or incomplete title/year/authors/venue/DOI for {ref}.")
            if not s(unit.get("support_reason")):
                self.note("NO_REASON", uid, "Explain what each locator supports and its scope.")
            if unit.get("review") != "aligned":
                self.note("REVIEW_PENDING", uid, "Agent's semantic review is missing or found a problem.")
            kind = unit.get("kind", "reported")
            if re.search(r"\{\{|\[\?|\bTODO\b|待补引|\[@", prose, re.I):
                self.note("PLACEHOLDER", uid, "Remove unresolved placeholders or embedded citation keys.")
            if kind not in ("reported", "comparison", "author_inference", "method", "result"):
                self.note("UNIT_KIND", uid, "Use a declared evidence kind.")
            if role == "background" and not refids and not study:
                self.note("BACKGROUND_UNSUPPORTED", uid, "Supply a concrete anchored background or problem statement.")
            if role == "related":
                g = self.groups.get(s(unit.get("theme")))
                if not refids or not g or not set(refids) <= set(g["references"]):
                    self.note("THEME_BINDING", uid, "Tie the unit to a valid theme and its literature.")
                if kind == "comparison" and len(refids) < 2:
                    self.note("COMPARISON_SINGLE", uid, "A comparison needs at least two evidenced works.")
            if role == "gap":
                limits = [x for x in substantive if x["type"] == "limitation" and x["source"] in refids]
                if kind != "author_inference" or not limits or not s(unit.get("scope")):
                    self.note("UNSUPPORTED_GAP", uid, "Gap needs local scope, author-inference label and actual literature limitations.")
                if re.search(r"\b(first ever|no prior (?:study|work)|nobody has)\b|首创|尚无任何|填补了.*空白", prose, re.I):
                    self.note("UNIVERSAL_GAP", uid, "Do not turn a corpus-limited gap into a field-wide novelty claim.")
            if kind == "author_inference" and (not substantive or not s(unit.get("scope"))):
                self.note("INFERENCE_SCOPE", uid, "Mark inference scope and support.")
            if role == "contribution":
                req = {"method"} if kind == "method" else {"result", "figure", "table"}
                if not any(x["type"] in req for x in study) or kind not in ("method", "result"):
                    self.note("CONTRIBUTION_UNSUPPORTED", uid, "A contribution needs its own method or result/figure/table evidence.")
                if not s(unit.get("scope")):
                    self.note("CONTRIBUTION_SCOPE", uid, "Keep dataset/conditions or method boundary explicit.")
            grounded = set().union(*(numbers(a["quote"]) for a in substantive))
            ungrounded = numbers(prose) - grounded
            # A bare year/label/measurement may have been stated with a unit in its source.
            ungrounded = {(v, unit) for v, unit in ungrounded if unit or not any(n == v for n, _ in grounded)}
            if ungrounded:
                labels = ", ".join(" ".join(filter(None, pair)) for pair in sorted(ungrounded))
                self.note("NUMBERS_UNSUPPORTED", uid, f"Signed values or units absent from substantive evidence: {labels}.")
            if before == len(self.notes):
                self.units.append({**unit, "id": uid, "text": prose, "role": role, "kind": kind,
                                   "evidence": anchor_ids, "citations": explicit})
        live_gaps = {u["id"] for u in self.units if u["role"] == "gap"}
        retained = []
        for u in self.units:
            if u["role"] == "contribution":
                links = items(u.get("gap_links"))
                if not links or any(not isinstance(x, str) or x not in live_gaps for x in links):
                    self.note("GAP_LINK_UNRESOLVED", u["id"], "Explain and link the contribution to a retained gap.")
                    continue
            retained.append(u)
        self.units = retained
        answered = {g for u in self.units if u["role"] == "contribution" for g in u["gap_links"]}
        for gid in sorted(live_gaps - answered):
            self.note("GAP_NOT_ADDRESSED", gid, "No retained contribution addresses the identified gap.")
        for role in ROLES:
            if not any(u["role"] == role for u in self.units):
                self.note("ROLE_MISSING", role, "No verified material supports completion of this part.")
        for gid, g in self.groups.items():
            related = [u for u in self.units if u["role"] == "related" and u.get("theme") == gid]
            used = {c for u in related for c in u["citations"]}
            if set(g["references"]) - used:
                self.note("THEME_COVERAGE", gid, "Theme references are missing from retained prose.")
            if not any(u["kind"] == "comparison" for u in related) and not s(g.get("comparison_limit")):
                self.note("NO_THEME_COMPARISON", gid, "No defensible comparison within theme; report limited evidence.")
        if self.groups and not any(u["kind"] == "comparison" and u["role"] == "related" for u in self.units):
            self.note("COMPARE_UNAVAILABLE", "related", "Source set did not support any reviewed cross-work comparison.")
        cited = {r for u in self.units for r in u["citations"]}
        core = [k for k, v in self.sources.items() if v.get("priority") in ("key", "recent")]
        omitted = self.plan.get("coverage_exclusions")
        omitted = omitted if isinstance(omitted, dict) else {}
        for sid in sorted(set(core) - cited):
            if not s(omitted.get(sid)):
                self.note("CORE_SOURCE_UNCOVERED", sid, "Cite this required work where relevant or give an evidence-based exclusion reason.")

    def comparison_matrix(self, traces):
        matrix = []
        for gid, group in self.groups.items():
            claims = [u for u in traces if u["role"] == "related" and u.get("theme") == gid]
            refs = []
            for sid in group["references"]:
                anchors = {a["id"]: a for a in self.anchors.values() if a["source"] == sid and a["type"] != "metadata"}
                rows = [u for u in claims if sid in u["citations"]]
                by_dimension = {}
                for entry in anchors.values():
                    by_dimension.setdefault(entry["type"], []).append(entry)
                refs.append({"source": sid, "title": self.sources[sid].get("title"),
                             "evidence_by_dimension": by_dimension,
                             "claim_lines": [{"id": u["id"], "line": u["output_line"]} for u in rows],
                             "dimensions_not_reported_in_reviewed_anchors":
                                 [k for k in ("target", "method", "condition", "result", "limitation")
                                  if k not in by_dimension]})
            matrix.append({"theme": gid, "label": group["label"], "comparison_dimension": group["dimension"],
                           "comparison_rationale": group["rationale"], "references": refs,
                           "comparisons": [u["id"] for u in claims if u["kind"] == "comparison"]})
        return matrix

    def render(self, style, language):
        zh = language.lower().startswith("zh")
        labels = (["引言", "相关工作", "参考文献", "据此，"]
                  if zh else ["Introduction", "Related Work", "References", "Across the studies reviewed here,"])
        headings = self.plan.get("headings", {})
        if not isinstance(headings, dict):
            headings = {}
        title, related, refs = [s(headings.get(k)) or v
                                for k, v in zip(("introduction", "related", "references"), labels)]
        lines, traces, order = [], [], {}
        cited = {sid for unit in self.units for sid in unit["citations"]}
        by_author_year, suffixes = {}, {}
        for sid in sorted(cited):
            src = self.sources[sid]
            label = s(src.get("author_label")) or ", ".join(src["authors"])
            by_author_year.setdefault((label.casefold(), src["year"]), []).append(sid)
        if style == "author-year":
            for ids in by_author_year.values():
                if len(ids) > 1:
                    for i, sid in enumerate(sorted(ids, key=lambda k: (self.sources[k]["title"].casefold(), k))):
                        suffixes[sid] = year_suffix(i)

        def add(unit):
            prose = unit["text"]
            if unit["kind"] == "author_inference":
                lead = self.plan.get("inference_prefix")
                lead = s(lead) or labels[3]
                if lead.endswith(",") and re.match(r"^(?:A|An|The|This|These|Those|Neither|Both|No|Only|One|Among)\s", prose):
                    prose = prose[0].lower() + prose[1:]
                prose = lead + ("" if lead.endswith(("，", "：", "、", "。")) else " ") + prose
            citations = []
            for sid in unit["citations"]:
                order.setdefault(sid, len(order) + 1)
                src = self.sources[sid]
                tag = s(src.get("author_label")) or ", ".join(src["authors"])
                citations.append(str(order[sid]) if style == "numeric" else f"{tag} {src['year']}{suffixes.get(sid, '')}")
            if citations:
                sep = ", " if style == "numeric" else "; "
                mark = "[" + sep.join(citations) + "]" if style == "numeric" else "(" + sep.join(citations) + ")"
                punct = re.search(r"[.!?。！？]$", prose)
                prose = prose[:punct.start()] + " " + mark + punct.group() if punct else prose + " " + mark
            lines.append(prose)
            traces.append({**unit, "output_line": len(lines), "rendered_sentence": prose,
                           "evidence": [self.anchors[a] for a in unit["evidence"]]})

        lines.extend(["## " + title, ""])
        for role in ("background", "gap", "contribution"):
            selected = [u for u in self.units if u["role"] == role]
            for u in selected:
                add(u)
            if selected:
                lines.append("")
        lines.extend(["## " + related, ""])
        for gid, g in self.groups.items():
            selected = [u for u in self.units if u["role"] == "related" and u.get("theme") == gid]
            if selected:
                lines.extend(["### " + s(g["label"]), ""])
                for u in selected:
                    add(u)
                lines.append("")
        if order:
            lines.extend(["## " + refs, ""])
        for sid, number in order.items():
            src = self.sources[sid]
            authors = ", ".join(src["authors"])
            row = f"{authors} ({src['year']}{suffixes.get(sid, '')}). {src['title']}. {src['venue']}."
            row += (" https://doi.org/" + src["doi"]) if src["doi"] else ""
            if style == "numeric":
                row = f"{number}. " + row
            lines.append(row)
        return "\n".join(lines).rstrip() + "\n", traces, order


def required_fields(contract):
    if isinstance(contract, list):
        fields = {}
        for field in contract:
            if isinstance(field, str):
                fields[field] = None
            elif isinstance(field, dict):
                name = field.get("name") or field.get("field") or field.get("key")
                if isinstance(name, str):
                    fields[name] = field
        return fields
    if isinstance(contract, dict):
        declared = required_fields(items(contract.get("required")))
        if "properties" in contract and isinstance(contract["properties"], dict):
            return {**declared, **contract["properties"]}
        if "fields" in contract and isinstance(contract["fields"], (list, dict)):
            return {**declared, **required_fields(contract["fields"])}
        if set(contract) <= {"type", "$schema", "required", "additionalProperties", "description", "title"}:
            return declared
        return contract
    return {}


def check_expected_type(value, hint):
    if isinstance(hint, str):
        t = {"dict": "object", "list": "array", "str": "string", "int": "integer",
             "float": "number", "bool": "boolean"}.get(hint, hint)
        return (t not in TYPES or
                (isinstance(value, TYPES[t]) and not (t in {"integer", "number"} and isinstance(value, bool))))
    if isinstance(hint, dict):
        t = hint.get("type")
        if isinstance(t, list):
            if not any(check_expected_type(value, x) for x in t):
                return False
        elif isinstance(t, str) and not check_expected_type(value, t):
            return False
        if isinstance(hint.get("enum"), list) and value not in hint["enum"]:
            return False
        if isinstance(value, dict):
            if any(k not in value for k in items(hint.get("required"))):
                return False
            props = hint.get("properties")
            if isinstance(props, dict) and any(k in value and not check_expected_type(value[k], v)
                                               for k, v in props.items()):
                return False
        if isinstance(value, list) and isinstance(hint.get("items"), (dict, str)):
            return all(check_expected_type(v, hint["items"]) for v in value)
    return True


def run(args):
    root, output = args.root.resolve(), args.out.resolve()
    out = output
    out.mkdir(parents=True, exist_ok=True)
    case = {}
    fatal = False
    initial = []
    try:
        case = read_json(args.case)
        if not isinstance(case, dict):
            case = {}
            raise ValueError("case must be a JSON object")
    except (ValueError, OSError) as exc:
        initial.append({"code": "CASE_READ", "target": str(args.case), "reason": str(exc)})
        fatal = True
    try:
        plan = read_json(args.plan)
        if not isinstance(plan, dict):
            raise ValueError("plan must be a JSON object")
    except (ValueError, OSError) as exc:
        initial.append({"code": "PLAN_READ", "target": str(args.plan), "reason": str(exc)})
        plan = {}
        fatal = True
    audit = Audit(root, plan)
    audit.notes.extend(initial)
    style = args.style or plan.get("citation_style") or "numeric"
    if style not in ("numeric", "author-year"):
        audit.note("CITATION_STYLE_PENDING", "style", "Requested style requires a verified external formatter; provisional numeric draft.")
        style = "numeric"
    language = s(plan.get("language")) or "en"
    audit.register_sources()
    audit.register_anchors()
    audit.register_groups()
    audit.register_units()
    draft, traces, sequence = audit.render(style, language)
    path = out / "manuscript.md"
    path.write_text(draft, encoding="utf-8", newline="\n")
    matrix = audit.comparison_matrix(traces)
    save_json(out / "comparison-matrix.json", {"themes": matrix,
              "scope": "Absence from reviewed anchors does not prove absence in the original paper."})
    coverage = {"themes": list(audit.groups.values()), "cited_ids": list(sequence),
                "uncited_ids": [k for k,v in audit.sources.items() if v["kind"] == "reference" and k not in sequence],
                "exclusion_reasons": plan.get("coverage_exclusions", {}),
                "scope": plan.get("coverage_scope", "Supplied source set."),
                "met_roles": [role for role in ROLES if any(u["role"] == role for u in traces)]}
    audit_doc = {"claims": traces, "sources": list(audit.sources.values()), "coverage": coverage,
                 "omissions": audit.notes, "version": VERSION,
                 "manuscript_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                 "matrix_sha256": hashlib.sha256((out / "comparison-matrix.json").read_bytes()).hexdigest()}
    change = [{"action": "retain", "id": u["id"], "output_line": u["output_line"],
               "reason": u["support_reason"]} for u in traces]
    change.extend(v for v in items(plan.get("changes")) if isinstance(v, dict))
    unknown = [item for item in items(plan.get("uncertainty")) if isinstance(item, (str, dict))]
    reason = "Case/plan cannot be processed." if fatal else "See checks and omissions in claim-audit.json."
    payload = {"case_id": case.get("case_id", case.get("id")), "status": "success",
               "status_reason": reason, "manuscript": "manuscript.md",
               "artifacts": ["manuscript.md", "claim-audit.json", "comparison-matrix.json"], "sources": list(audit.sources.values()),
               "uncertainty": unknown, "changes": change, "claims": traces, "citation_coverage": coverage,
               "citation_style": style, "language": language, "checks": {"retained_claims": len(traces),
               "anchored_quotes": len(audit.anchors), "cited_works": len(sequence), "findings": len(audit.notes)},
               "limitations": ["Exact quotes and metadata matches do not prove semantic entailment; the stated review is an Agent judgment."],
               "output_contract": case.get("output_contract")}
    aliases = {"manuscript_path": "manuscript", "editable_manuscript": "manuscript", "draft": "manuscript",
               "change_records": "changes", "change_log": "changes", "evidence": "claims", "source_map": "claims",
               "coverage": "citation_coverage", "limitations_and_uncertainty": "uncertainty"}
    contract = required_fields(case.get("output_contract"))
    extra = plan.get("contract_values")
    extra = extra if isinstance(extra, dict) else {}
    managed = {"case_id", "status", "status_reason", "sources", "uncertainty", "changes"}
    if payload["case_id"] is None:
        audit.note("CASE_ID_MISSING", "case_id", "No case_id/id in actual input.")
    for key, hint in contract.items():
        alias = aliases.get(key)
        if key == "status":
            continue
        available = key in payload or key in extra or (alias and alias in payload)
        value = payload.get(key) if key in managed else extra.get(key, payload.get(key, payload.get(alias)))
        if not available or not check_expected_type(value, hint):
            audit.note("CONTRACT_UNRESOLVED", key, "Populate exact documented meaning/type in contract_values; field retained.")
            if key not in managed:
                payload[key] = None
        else:
            payload[key] = value
    states = {"success": "success", "partial": "partial", "error": "error"}
    state_aliases = plan.get("status_labels")
    if isinstance(state_aliases, dict):
        states.update({k: v for k, v in state_aliases.items() if k in states and s(v)})
    status_hint = contract.get("status")
    status_enum = status_hint.get("enum") if isinstance(status_hint, dict) else None
    if isinstance(status_enum, list):
        inferred = {"success": ("completed", "complete", "ok"), "partial": ("partially_completed",),
                    "error": ("failed", "blocked", "unable_to_determine")}
        for k, v in states.copy().items():
            if v not in status_enum and v == k:
                states[k] = next((alt for alt in inferred[k] if alt in status_enum), v)
        projected = "error" if fatal or not traces else ("partial" if unknown or audit.notes else "success")
        if states[projected] not in status_enum:
            audit.note("STATUS_CONTRACT", "status", "Map the actual outcome to a permissible honest status in status_labels.")
    payload["uncertainty"].extend(audit.notes)
    payload["checks"]["findings"] = len(audit.notes)
    state = "error" if fatal or not traces else ("partial" if payload["uncertainty"] else "success")
    payload["status"] = states[state]
    if state == "success":
        payload["status_reason"] = "Core evidence checks passed; semantic review and output scope are recorded."
    save_json(out / "claim-audit.json", audit_doc)
    save_json(out / "result.json", payload)
    print(json.dumps({"status": payload["status"], "retained": len(traces), "findings": len(audit.notes)}))
    return {"success": 0, "partial": 2, "error": 1}[state]



def verify_artifacts(args):
    out = args.out
    audit = read_json(out / "claim-audit.json")
    result = read_json(out / "result.json")
    case = read_json(args.case)
    expected = case.get("case_id", case.get("id"))
    faults = []
    if expected != result.get("case_id") or case.get("output_contract") != result.get("output_contract"):
        faults.append("case ID or contract changed")
    if result.get("claims") != audit.get("claims"):
        faults.append("claim list drift")
    for field, hint in required_fields(case.get("output_contract")).items():
        if field not in result or not check_expected_type(result[field], hint):
            faults.append(f"contract field not fulfilled: {field}")
    manuscript = (out / "manuscript.md").read_bytes()
    if hashlib.sha256(manuscript).hexdigest() != audit["manuscript_sha256"]:
        faults.append("manuscript bytes changed")
    if hashlib.sha256((out / "comparison-matrix.json").read_bytes()).hexdigest() != audit["matrix_sha256"]:
        faults.append("comparison matrix changed")
    lines = manuscript.decode("utf-8").splitlines()
    for unit in audit["claims"]:
        line = unit["output_line"]
        if not 1 <= line <= len(lines) or lines[line - 1] != unit["rendered_sentence"]:
            faults.append(f"claim changed at {line}")
        for anchor in unit["evidence"]:
            try:
                raw = path_in(args.root, anchor["file"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != anchor["source_sha256"]:
                    faults.append(f"source bytes changed: {anchor['id']}")
            except (OSError, ValueError):
                faults.append(f"source unavailable: {anchor['id']}")
    for source in audit["sources"]:
        try:
            if source.get("original_file") and hashlib.sha256(path_in(args.root, source["original_file"]).read_bytes()).hexdigest() != source["original_sha256"]:
                faults.append(f"original source changed: {source['id']}")
        except (OSError, ValueError):
            faults.append(f"original source unavailable: {source['id']}")
    print(json.dumps({"passed": not faults, "status": result["status"], "claims": len(audit["claims"]),
                      "findings": faults}, ensure_ascii=False))
    return int(bool(faults))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--case", type=Path, default=Path("/input/case.json"))
    parser.add_argument("--root", type=Path, default=Path("/input"))
    parser.add_argument("--plan", type=Path, default=Path("/app/work/plan.json"))
    parser.add_argument("--out", type=Path, default=Path("/app/output"))
    parser.add_argument("--style", choices=("numeric", "author-year"))
    parser.add_argument("--check", action="store_true", help="Verify final artifacts and source versions")
    args = parser.parse_args()
    try:
        return verify_artifacts(args) if args.check else run(args)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"artifact verification or output failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
