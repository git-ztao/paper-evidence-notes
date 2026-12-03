"""Apply source-anchored citation edits without regenerating manuscript prose."""
import hashlib
import re
from pathlib import Path

from library import clean, display, norm
from reconcile import SUPPORT

CANDIDATES = re.compile(r"(?<!\\)(?:<sup>\[?\d+(?:\s*[,，;；–—-]\s*\d+)*\]?</sup>|\[(?:\d+[a-z]?(?:\s*[,，;；–—-]\s*\d+[a-z]?)*|[?？]|cite(?:\s+needed)?|citation\s+needed|待引用|@[^\[\]\n]+|\^ref[^\[\]\n]+)\]|\{\{cite:[^{}\n]+\}\}|(?<!\w)-?@[\w][\w:./+?-]*|[⁰¹²³⁴⁵⁶⁷⁸⁹]+(?:[⁻–,，][⁰¹²³⁴⁵⁶⁷⁸⁹]+)*|\([^()\n]{1,90}(?:19|20)\d\d[a-z]?(?:;[^()\n]{1,90})?\)|\\(?:supercite|autocite|parencite|textcite|citet|citep|cite)\{[^{}\n]+\})", re.I)


def ref_key(canonical):
    return "ref-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def _ignored(lines):
    fence = None
    front = bool(lines and lines[0].strip() == "---")
    for index, line in enumerate(lines, 1):
        s = line.lstrip()
        if front:
            if index > 1 and line.strip() in {"---", "..."}:
                front = False
            yield index
            continue
        match = re.match(r"(`{3,}|~{3,})", s)
        if match:
            current = match[0]
            if fence and current[0] == fence[0] and len(current) >= len(fence) and not s[len(current):].strip():
                fence = None
            elif not fence:
                fence = current
            yield index
        elif fence is not None or line.startswith(("    ", "\t")) and re.match(r"\s+(?:[`{]|\w+\s*=)", line):
            yield index


PROTECTED = re.compile(r"(\x60+).*?\1|\$[^$\n]+\$|!?\[[^\]\n]*\]\([^)\n]*\)|<https?://[^>]+>|https?://[^\s)]+")
BOUNDARY = " \t.,;:!?。．，；：！？）)]”’\"'"


def claim_boundary(text, point, claim_end):
    return not text[min(point, claim_end):max(point, claim_end)].strip(BOUNDARY)


def inventory(lines, skip):
    for index, line in enumerate(lines, 1):
        if index in skip:
            continue
        spans = [m.span() for m in PROTECTED.finditer(line)]
        for match in CANDIDATES.finditer(line):
            if any(a <= match.start() < b for a, b in spans):
                continue
            if line[match.end():].startswith("(") and match[0].startswith("["):
                continue  # Markdown link label.
            yield {"line": index, "column": match.start() + 1, "end_column": match.end() + 1, "quote": match[0]}


def span(spec, lines):
    line, target = spec.get("line"), spec.get("quote")
    if type(line) is not int or not 1 <= line <= len(lines) or not isinstance(target, str) or not target.strip() or "\n" in target:
        raise ValueError("anchor requires positive line and an exact nonempty single-line quote")
    text = lines[line - 1]
    col = spec.get("column")
    if col is not None:
        if type(col) is not int or col < 1 or text[col - 1:col - 1 + len(target)] != target:
            raise ValueError(f"anchor column does not identify exact quote at line {line}")
        start = col - 1
    else:
        if text.count(target) != 1:
            raise ValueError(f"anchor is missing or ambiguous at line {line}; supply exact column")
        start = text.index(target)
    return line, start, start + len(target)


def bibliography_bounds(plan, lines):
    bounds = plan.get("bibliography_range")
    if bounds:
        if (not isinstance(bounds, list) or len(bounds) != 2 or any(type(x) is not int for x in bounds)
                or not 1 <= bounds[0] <= bounds[1] <= len(lines)):
            raise ValueError("bibliography_range must be [first_line, last_line] including its heading")
        return set(range(bounds[0], bounds[1] + 1))
    return set()


def plan_edits(plan, lines, original_path, biblines, lookup, evidence):
    skip = set(_ignored(lines)) | biblines
    accepted, uncertainty, changes, resolved = [], [], [], []
    seen_ids = set()
    candidates = list(inventory(lines, skip))
    candidate_map = {}
    for item in candidates:
        candidate_map.setdefault(item["line"], []).append((item["column"] - 1, item["end_column"] - 1))
    for i, entry in enumerate(plan.get("edits", []), 1):
        key = entry.get("id", f"citation-{i}") if isinstance(entry, dict) else f"citation-{i}"
        try:
            if not isinstance(entry, dict) or key in seen_ids or not isinstance(key, str) or not key:
                raise ValueError("edit ID must be a unique nonempty string")
            seen_ids.add(key)
            action = entry.get("action")
            anchor = entry["anchor"]
            line, start, end = span(anchor, lines)
            reason = clean(entry.get("reason"))
            if line in skip or action not in {"insert", "replace", "remove", "ignore", "needs_citation"}:
                raise ValueError("unsupported action or anchor in excluded code/metadata/bibliography")
            if action in {"replace", "remove"}:
                marks = [(s, e) for s, e in candidate_map.get(line, []) if start <= s and e <= end]
                span_left = start
                only_markers = bool(marks)
                for s, e in marks:
                    only_markers = only_markers and not lines[line - 1][span_left:s].strip(" \t,;，；")
                    span_left = e
                only_markers = only_markers and not lines[line - 1][span_left:end].strip(" \t,;，；")
                # A nonstandard source marker must be declared explicitly as an exact case-specific token.
                if not only_markers and not (anchor["quote"] in plan.get("case_specific_markers", []) and reason):
                    raise ValueError("replace/remove may consume citation markers only; declare a case-specific marker and reason if needed")
            if action == "replace" and not entry.get("claim"):
                raise ValueError("replace requires a separate actual claim anchor")
            claim = entry.get("claim") or anchor
            cline, cstart, cend = span(claim, lines)
            if cline in skip:
                raise ValueError("claim points to code/metadata/bibliography")
            if action in {"insert", "replace"} and (line != cline or end < cstart or start > cend + 4):
                raise ValueError("citation and claim must be on the same line and at the same claim boundary")
            source = {"file": original_path, "line": line, "column": start + 1, "end_column": end + 1, "quote": anchor["quote"]}
            claim_source = {"file": original_path, "line": cline, "column": cstart + 1, "end_column": cend + 1, "quote": claim["quote"]}
            referenced, discarded = {}, []
            for link in entry.get("references", []):
                link_id = link.get("ref")
                try:
                    ref = lookup(link["ref"])
                    relation = link.get("relation", "unverified")
                    rationale = clean(link.get("rationale"))
                    quotes = [evidence.check(x) for x in link.get("evidence", [])]
                    if relation not in SUPPORT:
                        raise ValueError("unknown support label")
                    if relation != "supports" or not rationale or not quotes:
                        discarded.append({"ref": link_id, "relation": relation, "rationale": rationale, "evidence": quotes})
                        continue
                    ver = ref["metadata_verification"]["state"]
                    if ver in {"metadata_conflict", "invalid_doi", "conflicting_registry_snapshots"}:
                        raise ValueError(f"canonical record {ref['canonical_key']} has {ver}")
                    if not all(ref[k] for k in ("title", "authors", "year")):
                        raise ValueError(f"canonical record {ref['canonical_key']} lacks title, author, or year")
                    # A version-specific finding cannot be reassigned silently to a formally published version.
                    cited_as = link.get("evidence_for", ref["canonical_key"])
                    if cited_as not in ref["origin_ids"]:
                        raise ValueError("evidence_for needs an origin ID of the resolved reference")
                    if cited_as != ref["canonical_key"] and any(v["source"] == cited_as and v["linked_version"] for v in ref["variations"]):
                        raise ValueError("evidence points to a different version; locate supporting evidence in the selected version")
                    identities = [evidence.identity(raw, ref) for raw in link.get("evidence", [])]
                    if not all(identities):
                        raise ValueError("evidence source identity is missing or mismatched: attach a verified DOI/title header from the same evidence file")
                    for quote, identity in zip(quotes, identities):
                        quote["work_identity"] = identity
                    if link.get("locator") and not re.fullmatch(r"[^\[\]@;\n]{1,60}", str(link["locator"])):
                        raise ValueError("unsafe or overlong locator; use a short page or section label")
                    if link.get("locator") and plan.get("style") == "footnote":
                        raise ValueError("generic footnote mode cannot store per-citation locators; use exact CSL note mode")
                    k = ref["canonical_key"]
                    if k in referenced and referenced[k]["locator"] != clean(link.get("locator")):
                        raise ValueError("several citation locators for the same canonical key in a single edit")
                    old = referenced.get(k, {}).get("evidence", [])
                    referenced[k] = {"ref": k, "from": link_id, "bibliography_key": ref_key(k), "relation": relation,
                                     "rationale": rationale, "evidence": old + [q for q in quotes if q not in old],
                                     "locator": clean(link.get("locator")), "metadata_state": ver}
                except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    discarded.append({"ref": link_id, "relation": "unverified", "detail": str(exc)})
            if discarded:
                uncertainty.append({"code": "reference_not_applied", "id": key, "source": source, "references": discarded})
            if action in {"ignore", "remove", "needs_citation"} and not reason:
                raise ValueError(f"{action} requires an explanation")
            if action == "needs_citation" or (action in {"insert", "replace"} and not referenced):
                uncertainty.append({"code": "claim_unresolved", "id": key, "source": claim_source, "detail": reason or "no supported reference"})
                continue
            if action == "ignore":
                resolved.append((line, start, end))
                changes.append({"action": "ignore_nonreference", "id": key, "before": source, "reason": reason})
                continue
            after_start, after_end = start, end
            if action == "insert":
                where = entry.get("position", "after")
                if where == "before_punctuation":
                    if lines[line - 1][end - 1] not in ".。!！?？;；,，:：":
                        raise ValueError("before_punctuation requires final punctuation in the exact quote")
                    after_start = after_end = end - 1
                elif where in {"before", "after"}:
                    after_start = after_end = start if where == "before" else end
                else:
                    raise ValueError("unknown insertion position")
            if action in {"insert", "replace"}:
                original_line = lines[line - 1]
                if not claim_boundary(original_line, after_start, cend):
                    raise ValueError("resolved citation marker is not at the anchored claim end")
                if any((a < after_start < b if after_start == after_end else after_start < b and after_end > a)
                       for a, b in (m.span() for m in PROTECTED.finditer(original_line))):
                    raise ValueError("citation edit falls inside protected inline code/link/math")
            for other in accepted:
                if other["line"] != line:
                    continue
                left, right = other["start"], other["end"]
                if max(left, after_start) < min(right, after_end) or left <= after_start <= right and after_start == after_end or after_start <= left <= after_end and left == right:
                    raise ValueError(f"edits {key} and {other['id']} overlap; combine references or separate the source spans")
            if action != "insert":
                resolved.append((line, start, end))
            if action in {"remove", "replace"} and not reason:
                reason = "replace the original marker with supported and reconciled references"
            accepted.append({"id": key, "action": action, "line": line, "start": after_start, "end": after_end,
                             "source": source, "claim": claim_source, "references": list(referenced.values()), "reason": reason,
                             "prefix": entry.get("prefix"), "suffix": entry.get("suffix", "")})
        except (KeyError, OSError, TypeError, AttributeError, ValueError) as exc:
            uncertainty.append({"code": "edit_not_applied", "id": key, "detail": str(exc), "anchor": entry.get("anchor") if isinstance(entry, dict) else None})

    for candidate in candidates:
        line, start, end = candidate["line"], candidate["column"] - 1, candidate["end_column"] - 1
        if not any(line == l and a <= start and end <= b for l, a, b in resolved):
            uncertainty.append({"code": "marker_not_reviewed", "source": {"file": original_path, **candidate},
                                "detail": "existing pattern may be a legacy citation or a false positive; review its meaning"})
    return sorted(accepted, key=lambda x: (x["line"], x["start"], x["end"])), candidates, changes, uncertainty


def _family(row):
    a = row["authors"][0]
    literal = a.get("literal", "")
    x = a.get("family") or (literal.split()[-1] if literal.split() else "")
    if len(row["authors"]) == 2:
        b = row["authors"][1]
        second = b.get("family") or (b.get("literal") or "").split()[-1]
        x += " & " + second
    if len(row["authors"]) > 2:
        x += " et al."
    return x


def _sort(row):
    return (tuple(norm(a.get("family") or a.get("literal")) for a in row["authors"]), row["year"], norm(row["title"]), row["canonical_key"])


def _letters(n):
    out = ""
    while n:
        n, remainder = divmod(n - 1, 26)
        out = chr(97 + remainder) + out
    return out


def style_data(edits, refs, style):
    keys = list(dict.fromkeys(link["ref"] for x in edits for link in x["references"]))
    order = sorted(keys, key=lambda k: _sort(refs[k])) if style == "author-year" else keys
    nums = {key: i for i, key in enumerate(order, 1)}
    author_year = {}
    if style == "author-year":
        by_label = {}
        for key in order:
            row = refs[key]
            by_label.setdefault((_family(row), row["year"]), []).append(key)
        for (author, yr), group in by_label.items():
            for i, key in enumerate(group, 1):
                author_year[key] = {"author": author, "year": yr + (_letters(i) if len(group) > 1 else "")}
    return order, nums, author_year


def render_marker(edit, style, nums, author_year, mode):
    if edit["action"] == "remove":
        return ""
    links = edit["references"]
    if mode == "pandoc":
        text = "[" + "; ".join(f"@{x['bibliography_key']}" + (", " + x["locator"] if x["locator"] else "") for x in links) + "]"
    elif style in {"numeric", "numeric-super", "footnote"}:
        parts = [str(nums[x["ref"]]) + (", " + x["locator"] if x["locator"] else "") for x in sorted(links, key=lambda x: nums[x["ref"]])]
        inner = ("; " if any(x["locator"] for x in links) else ", ").join(parts)
        if style == "numeric-super":
            text = f"<sup>[{inner}]</sup>"
        elif style == "footnote":
            text = "".join(f"[^ref{nums[x['ref']]}]" for x in sorted(links, key=lambda x: nums[x["ref"]]))
        else:
            text = f"[{inner}]"
    else:
        parts = []
        for x in links:
            labels = author_year[x["ref"]]
            parts.append(labels["author"] + ", " + labels["year"] + (", " + x["locator"] if x["locator"] else ""))
        text = "(" + "; ".join(parts) + ")"
    return text


def bibliography_entry(ref, style, number, labels):
    author, year = display(ref["authors"]), ref["year"]
    components = [author, f"({labels.get('year', year)})" if style == "author-year" else year, ref["title"]]
    host = ref["container"] or ref["publisher"]
    if ref["volume"] or ref["issue"] or ref["pages"]:
        host = ", ".join(filter(None, [host, ref["volume"] + ("(" + ref["issue"] + ")" if ref["issue"] else ""), ref["pages"]]))
    components.extend([f"[{ref['type']}]", host, ("https://doi.org/" + ref["doi"]) if ref["doi"] else ref["url"]])
    prefix = f"[{number}] " if style in {"numeric", "numeric-super", "footnote"} else ""
    return prefix + ". ".join(z.rstrip(".") for z in components if z) + "."


def apply_edits(lines, edits, bibliography, nums, author_year, biblines, style, mode, heading):
    by_line, output, trace = {}, [], []
    for edit in edits:
        by_line.setdefault(edit["line"], []).append(edit)
    for row, line in enumerate(lines, 1):
        if row in biblines:
            if row == min(biblines):
                _append_bib(output, bibliography, heading, mode)
            continue
        start, applied = 0, ""
        for edit in by_line.get(row, []):
            a, b, action = edit["start"], edit["end"], edit["action"]
            applied += line[start:a]
            marker = render_marker(edit, style, nums, author_year, mode)
            prefix = edit["prefix"]
            if prefix is None:
                word_boundary = a > 0 and not line[a - 1].isspace()
                prefix = " " if action == "insert" and word_boundary and (mode == "pandoc" or style in {"author-year", "numeric"}) else ""
            suffix = edit["suffix"]
            if any(not isinstance(s, str) or re.search(r"[^ \t]", s) for s in (prefix, suffix)):
                raise ValueError(f"edit {edit['id']}: prefix and suffix may contain only spaces or tabs")
            column = len(applied) + len(prefix) + 1
            applied += prefix + marker + suffix
            start = b
            trace.append({"action": action, "id": edit["id"], "before": edit["source"], "claim": edit["claim"], "rendered": marker,
                          "after": {"line": len(output) + 1, "column": column, "end_column": column + len(marker)},
                          "references": [{**x, "number": nums[x["ref"]], **({"label": author_year[x["ref"]]} if x["ref"] in author_year else {})} for x in edit["references"]],
                          "reason": edit["reason"]})
        output.append(applied + line[start:])
    if not biblines:
        _append_bib(output, bibliography, heading, mode)
    return "\n".join(output) + "\n", trace


def _append_bib(output, bibliography, heading, mode):
    if output and output[-1]:
        output.append("")
    output.append("## " + heading)
    output.append("")
    if mode == "pandoc":
        output.extend(["::: {#refs}", ":::", ""])
    else:
        output.extend(bibliography)
        output.append("")


def numeric_ambiguity(uncertainty):
    return any(u["code"] in {"marker_not_reviewed", "reference_not_applied", "edit_not_applied", "claim_unresolved"} for u in uncertainty)
