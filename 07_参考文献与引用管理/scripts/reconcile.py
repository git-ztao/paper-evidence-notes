"""Citation identity and source/claim evidence checks."""
import collections
import itertools
import json
import re
from pathlib import Path

from library import clean, conflict, dig, display, doi, duplicate_basis, first_author, load_library, norm, read, record, year


FIELDS = ("title", "authors", "year", "type", "container", "volume", "issue", "pages", "doi", "url", "publisher", "language", "edition", "isbn", "issn")
SUPPORT = {"supports", "partial", "context_only", "contradicts", "insufficient", "unverified"}


def resolve_path(value, base):
    return (base / value).resolve()


class Evidence:
    def __init__(self, base):
        self.base = base
        self.cache = {}

    def check(self, spec):
        file, exact = spec.get("file"), spec.get("quote")
        if not isinstance(file, str) or not isinstance(exact, str) or not exact.strip():
            raise ValueError("evidence needs a file and nonempty exact quote")
        path = resolve_path(file, self.base)
        if path not in self.cache:
            body = read(path)
            self.cache[path] = (body.splitlines(), dig(path))
        lines, sha = self.cache[path]
        start, end = spec.get("line"), spec.get("end_line", spec.get("line"))
        if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
            raise ValueError(f"invalid evidence line range in {file}")
        region = "\n".join(lines[start - 1:end])
        if region.count(exact) != 1:
            raise ValueError(f"evidence quote must occur once in {file}:{start}-{end}")
        # Derive columns from LF-normalized evidence and retain original file digest.
        off = region.index(exact)
        return {"file": spec.get("source_name", file), "line": start + region[:off].count("\n"),
                "end_line": start + region[:off + len(exact)].count("\n"),
                "column": len(region[:off].rsplit("\n", 1)[-1]) + 1, "quote": exact, "sha256": sha,
                **({"source_uri": spec["source_uri"]} if spec.get("source_uri") else {}),
                **({"upstream_locator": spec["upstream_locator"]} if spec.get("upstream_locator") else {})}


def _registry_map(spec, base):
    result = {}
    if not spec:
        return result
    for raw_path in spec if isinstance(spec, list) else [spec]:
        if isinstance(raw_path, dict):
            source_file = raw_path.get("source_name", raw_path["path"])
            raw_path = raw_path["path"]
        else:
            source_file = raw_path
        path = resolve_path(raw_path, base)
        payload = json.loads(read(path))
        checksum = dig(path)
        if isinstance(payload, dict) and isinstance(payload.get("message"), dict):
            payload = [payload["message"]]
        elif isinstance(payload, dict) and isinstance(payload.get("results"), list):
            payload = payload["results"]
        elif isinstance(payload, dict):
            payload = [payload]
        if not isinstance(payload, list):
            raise ValueError(f"registry payload {raw_path} must contain records or fetch results")
        for i, item in enumerate(payload, 1):
            if not isinstance(item, dict):
                raise ValueError(f"registry payload {raw_path} record {i} must be an object")
            body = item.get("record", item)
            d = doi(item.get("requested_doi") or (body or {}).get("DOI") or (body or {}).get("doi"))
            if not d:
                continue
            prior = result.get(d)
            provenance = {"file": source_file, "locator": f"record:{i}", "sha256": checksum}
            for key in ("endpoint", "retrieved_utc", "lookup_status", "http_status", "source_uri", "registry"):
                if key in item:
                    provenance[key] = item[key]
            if prior and prior[0] != body:
                result[d] = (None, {**provenance, "lookup_status": "conflicting_registry_snapshots", "other_snapshot": prior[1]})
            elif not prior:
                result[d] = (body, provenance)
    return result


def _author_parts(author):
    if author.get("family"):
        return norm(author["family"]), norm(author.get("given")), norm(author.get("suffix"))
    literal = clean(author.get("literal"))
    bits = literal.split()
    return norm(bits[-1]) if bits else "", norm(" ".join(bits[:-1])), ""


def _compatible_given(a, b):
    if not a or not b or a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) == 1:
        return bool(long_.startswith(short))
    # Can certify family and full names. Ambiguous multi-initial variants need explicit review.
    return False


def registry_check(entry, table):
    required = [key for key in ("title", "authors", "year") if not entry[key]]
    if entry["input_doi"] and not entry["doi"]:
        return {"state": "invalid_doi", "raw_doi": entry["input_doi"], "missing_fields": required}, {}
    if not entry["doi"] or entry["doi"] not in table:
        return {"state": "unverified", "reason": "no matching registry record supplied", "missing_fields": required}, {}
    raw, provenance = table[entry["doi"]]
    if raw is None:
        return {"state": provenance.get("lookup_status", "not_retrieved"), "source": provenance, "missing_fields": required}, {}
    remote = record(raw, provenance, "registry")
    if remote["doi"] != entry["doi"]:
        return {"state": "metadata_conflict", "conflicts": ["registry DOI differs from the lookup key"], "source": provenance}, {}
    conflicts, comparisons = [], []
    for f in ("title", "container", "volume", "issue", "pages", "publisher", "isbn", "issn"):
        if entry[f] and remote[f]:
            if norm(entry[f]) != norm(remote[f]):
                conflicts.append({"field": f, "input": entry[f], "registry": remote[f]})
            else:
                comparisons.append(f)
    if entry["year"] and remote["year"]:
        valid_years = {remote["year"], *[year(raw.get(k)) for k in ("published", "published-print", "published-online", "issued")]}
        if entry["year"] not in valid_years:
            conflicts.append({"field": "year", "input": entry["year"], "registry": sorted(valid_years - {""})})
        else:
            comparisons.append("year")
    if entry["authors"] and remote["authors"]:
        ours, theirs = list(map(_author_parts, entry["authors"])), list(map(_author_parts, remote["authors"]))
        if len(ours) != len(theirs) or any(a[0] != b[0] or not _compatible_given(a[1], b[1]) or a[2] and b[2] and a[2] != b[2] for a, b in zip(ours, theirs)):
            conflicts.append({"field": "authors", "input": display(entry["authors"]), "registry": display(remote["authors"])})
        else:
            comparisons.append("authors")
    if entry["type"] != "document" and remote["type"] != "document" and entry["type"] != remote["type"]:
        conflicts.append({"field": "type", "input": entry["type"], "registry": remote["type"]})
    if conflicts:
        return {"state": "metadata_conflict", "conflicts": conflicts, "source": provenance, "matched_fields": comparisons}, {}
    # Exact DOI is necessary. Require title equality plus a corroborating author or date to fill blanks.
    if "title" not in comparisons or not {"authors", "year"}.intersection(comparisons):
        return {"state": "identifier_resolved_identity_unconfirmed", "source": provenance, "matched_fields": comparisons, "missing_fields": required}, {}
    fills = {f: remote[f] for f in FIELDS if remote[f] and (not entry[f] or f == "type" and entry[f] == "document")}
    return {"state": "metadata_verified", "source": provenance, "matched_fields": comparisons,
            "missing_fields": [f for f in required if f not in fills]}, fills


def build_library(plan, base, evidence):
    originals, changes, uncertainty = [], [], []
    for spec in plan.get("libraries", []):
        try:
            if not isinstance(spec, dict) or not isinstance(spec.get("path"), str):
                raise ValueError("a library needs a path")
            originals.extend(load_library({**spec, "path": resolve_path(spec["path"], base), "source_name": spec.get("source_name", spec["path"])}))
        except (OSError, ValueError, TypeError) as exc:
            uncertainty.append({"code": "library_import_failed", "library": spec, "detail": str(exc)})
    by_id = {}
    keymap = collections.defaultdict(list)
    for item in originals:
        oid = item["origin_id"]
        if oid in by_id:
            keymap[item["key"]] = ["__collision__", oid]
            raise ValueError(f"duplicate imported key {oid}; supply distinct input IDs or distinct library labels")
        by_id[oid] = item
        keymap[item["key"]].append(oid)

    def exact(key):
        if key in by_id:
            return key
        if len(keymap.get(key, [])) == 1:
            return keymap[key][0]
        if keymap.get(key):
            raise ValueError(f"ambiguous reference {key}; use a qualified library::key")
        raise ValueError(f"reference {key} was not found in the imported library")

    try:
        registry = _registry_map(plan.get("registries"), base)
    except (OSError, ValueError, TypeError) as exc:
        registry = {}
        uncertainty.append({"code": "registry_import_failed", "detail": str(exc)})

    verified = {}
    for oid, item in by_id.items():
        verdict, fill = registry_check(item, registry)
        if fill:
            changes.append({"action": "fill_fields_from_registry", "record": oid, "fields": fill, "source": verdict["source"]})
        verified[oid] = ({**item, **fill}, verdict)

    groups = {oid: [oid] for oid in by_id}
    owner = {oid: oid for oid in by_id}
    explicit = set()

    def union(preferred, other):
        for oid in groups.pop(other):
            owner[oid] = preferred
            groups[preferred].append(oid)

    for merge in plan.get("merges", []):
        try:
            preferred = exact(merge["keep"])
            aliases = [exact(key) for key in merge["aliases"]]
            if not aliases or not clean(merge.get("rationale")):
                raise ValueError("merge requires aliases and a rationale")
            method = merge.get("method")
            if method not in {"same_work", "published_version"}:
                raise ValueError("explicit merge method must be same_work or published_version")
            if not merge.get("evidence"):
                raise ValueError("explicit merge must cite a source stating or supporting the equivalence/version link")
            proof = [evidence.check(x) for x in merge["evidence"]]
            leader = owner[preferred]
            joined = sorted({owner[alias] for alias in aliases} - {leader})
            if not joined:
                continue
            picked = verified[preferred][0]
            for group in joined:
                for other in groups[group]:
                    alt = verified[other][0]
                    if method == "same_work" and picked["doi"] and alt["doi"] and picked["doi"] != alt["doi"]:
                        raise ValueError("distinct DOIs cannot be collapsed as same_work")
                    if method == "published_version" and (picked["type"] in {"preprint", "document"} or alt["type"] == picked["type"]):
                        raise ValueError("published_version expects a formal canonical type and a differently typed version")
            for group in joined:
                union(leader, group)
            explicit.add(leader)
            changes.append({"action": "merge", "method": method, "kept": leader, "aliases": aliases, "rationale": merge["rationale"], "evidence": proof})
        except (OSError, ValueError, TypeError, KeyError) as exc:
            uncertainty.append({"code": "merge_not_applied", "merge": merge, "detail": str(exc)})

    # Limit pair construction to candidate buckets. Demand pairwise compatibility across joined groups.
    buckets = collections.defaultdict(list)
    for oid, (row, _) in verified.items():
        if row["doi"]:
            buckets[("doi", row["doi"])].append(oid)
        if row["title"] and first_author(row) and row["year"]:
            buckets[("title-author", norm(row["title"]), first_author(row))].append(oid)
    pairs = sorted({tuple(sorted(pair)) for group in buckets.values() for pair in itertools.combinations(group, 2)})
    for left, right in pairs:
        a, b = owner[left], owner[right]
        if a == b:
            continue
        evidence_for_identity = duplicate_basis(verified[left][0], verified[right][0])
        if not evidence_for_identity or not all(duplicate_basis(verified[l][0], verified[r][0]) for l in groups[a] for r in groups[b]):
            continue

        def quality(oid):
            rec, verdict = verified[oid]
            return (oid in explicit, verdict["state"] == "metadata_verified", bool(rec["doi"]), sum(bool(rec[f]) for f in FIELDS))

        keep, other = sorted((a, b), key=lambda oid: (*[-int(x) for x in quality(oid)], oid))
        alternatives = list(groups[other])
        union(keep, other)
        changes.append({"action": "merge", "method": "automatic_identity", "kept": keep, "aliases": alternatives,
                        "rationale": evidence_for_identity, "compared_records": [left, right]})

    pairs_left = []
    for left, right in pairs:
        if owner[left] == owner[right]:
            continue
        l, r = verified[left][0], verified[right][0]
        if l["doi"] and l["doi"] == r["doi"]:
            detail = "same DOI with conflicting metadata, version, or transitive identity"
        elif l["doi"] and r["doi"] and l["doi"] != r["doi"]:
            detail = "matching title/first author but different DOI; requires identity/version evidence"
        else:
            detail = "matching title/first author with incomplete or conflicting date, type, or container"
        pairs_left.append({"records": [left, right], "reason": detail})

    canonical = {}
    for lead, members in groups.items():
        base_record, reg = verified[lead]
        item = {f: base_record[f] for f in FIELDS}
        source_for_field = {f: lead for f in FIELDS if item[f]}
        registry_fields = {c["record"]: c["fields"] for c in changes if c["action"] == "fill_fields_from_registry"}
        for f in registry_fields.get(lead, {}):
            source_for_field[f] = {"record": lead, "registry": reg["source"]}
        field_disputes = []
        for oid in members[1:]:
            alt, alt_reg = verified[oid]
            changed_version = (alt["type"] != base_record["type"] or
                               bool(alt["doi"] and base_record["doi"] and alt["doi"] != base_record["doi"]))
            for field in FIELDS:
                if not alt[field]:
                    continue
                if not item[field] and not changed_version:
                    item[field] = alt[field]
                    source_for_field[field] = ({"record": oid, "registry": alt_reg["source"]}
                                               if field in registry_fields.get(oid, {}) else oid)
                elif item[field] and (norm(display(item[field])) != norm(display(alt[field])) if field == "authors" else norm(item[field]) != norm(alt[field])):
                    field_disputes.append({"field": field, "kept": item[field], "alternate": alt[field], "source": oid,
                                           "linked_version": changed_version})
        item.update(canonical_key=lead, origin_ids=members,
                    originals=[{**by_id[oid]["origin"], "origin_id": oid} for oid in members],
                    metadata_verification=reg, metadata_verification_by_origin={oid: verified[oid][1] for oid in members},
                    field_sources=source_for_field, variations=field_disputes)
        canonical[lead] = item
    return originals, canonical, lambda key: canonical[owner[exact(key)]], pairs_left, changes, uncertainty
