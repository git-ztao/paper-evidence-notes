#!/usr/bin/env python3
"""Check notes, source anchors, and explicit parts of a case output contract."""

import argparse
import hashlib
import json
import os
import sys
import tempfile
import unicodedata
from pathlib import Path


STATUSES = {"success", "partial", "unable_to_determine", "refused"}
FIELDS = {
    "research_question", "data", "method", "result", "conclusion",
    "limitation", "concept", "answer",
}
STATES = {"supported", "not_reported", "uncertain", "conflicting", "not_applicable"}
ROLES = {"support", "condition", "counterevidence", "context"}
CORE_FIELDS = {"research_question", "data", "method", "result", "conclusion", "limitation"}
VOICES = {"author_statement", "grounded_paraphrase", "reader_inference"}
SCHEMA_TYPES = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "boolean": (bool,),
    "integer": (int,),
    "number": (int, float),
    "null": (type(None),),
}
SCHEMA_ASSERTIONS = ("required", "properties", "type", "enum", "const", "additionalProperties")
COMPLEX_OBJECT_SCHEMA = {
    "allOf", "anyOf", "oneOf", "not", "if", "then", "else",
    "patternProperties", "dependencies", "dependentSchemas", "unevaluatedProperties",
}
MANUAL_NUMERIC = {"page", "paragraph", "block", "line", "line_start", "row", "slide"}
MANUAL_NAMED = {
    "page_label", "paragraph", "section", "heading", "table", "figure", "equation",
    "field", "cell", "json_pointer", "pointer", "xml_path", "jats_id", "sheet", "appendix",
}


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def in_set(value, choices):
    return isinstance(value, str) and value in choices


def positive_int(value):
    return type(value) is int and value > 0


def case_id_value(value):
    return has_text(value) or type(value) is int


def canonical_text(value):
    """Normalize NFC and space runs while preserving case, symbols, and punctuation."""
    return " ".join(unicodedata.normalize("NFC", value).split())


def sha256_value(value):
    if isinstance(value, str) and len(value) == 64:
        value = value.lower()
        if all(char in "0123456789abcdef" for char in value):
            return value
    return None


def same_json_value(left, right):
    """JSON equality distinguishes booleans from numbers, including in containers."""
    if type(left) is not type(right):
        return type(left) in (int, float) and type(right) in (int, float) and left == right
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_json_value(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(same_json_value(i, j) for i, j in zip(left, right))
    return left == right


def reject_constant(value):
    raise ValueError("invalid JSON constant: " + value)


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key: " + repr(key))
        obj[key] = value
    return obj


def decode_json(raw):
    return json.loads(raw, object_pairs_hook=unique_keys, parse_constant=reject_constant)


def locator_key(source_id, locator):
    return (source_id, json.dumps(locator, sort_keys=True, ensure_ascii=True))


def digest_file(path):
    fingerprint = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            fingerprint.update(block)
    return fingerprint.hexdigest()


def checked_scope(value):
    return has_text(value) or isinstance(value, list) and bool(value) and all(has_text(item) for item in value)


def locator_order(locator):
    if not isinstance(locator, dict):
        return None
    if positive_int(locator.get("line_start")):
        return "line", (locator["line_start"],)
    if positive_int(locator.get("page")):
        return "pdf", (locator["page"], locator.get("block") if positive_int(locator.get("block")) else 0)
    if positive_int(locator.get("paragraph")):
        return "paragraph", (locator["paragraph"],)
    return None


def manual_locator(value):
    if not isinstance(value, dict) or not value:
        return False
    if "page" in value and not positive_int(value["page"]):
        return False
    return (
        any(positive_int(value.get(key)) for key in MANUAL_NUMERIC)
        or any(has_text(value.get(key)) for key in MANUAL_NAMED)
    )


class Audit:
    def __init__(self, strict=False, require_core=False, input_path=None, original_overrides=None):
        self.errors = []
        self.warnings = []
        self.strict = strict
        self.require_core = require_core
        self.input_path = input_path
        self.input_file_sha256 = None
        self.original_overrides = original_overrides or {}
        self.original_digests = {}
        self.original_paths = set()
        self.source_replays = []
        self.source_sections = {}
        self.section_links = {}
        self.indexed_sources = set()
        self.checked_machine = 0
        self.checked_exact = 0
        self.checked_equivalent = 0
        self.manual_references = 0
        self.reviewed_notes = 0
        self.notes_checked = 0
        self.core_fields = set()
        self.contract_checks = set()

    def issue(self, severity, code, path, message):
        getattr(self, severity).append({"code": code, "path": path, "message": message})

    def error(self, code, path, message):
        self.issue("errors", code, path, message)

    def warn(self, code, path, message):
        self.issue("warnings", code, path, message)

    def read_object(self, path, label):
        try:
            raw = path.read_bytes()
            if label == "notes_file":
                self.input_file_sha256 = hashlib.sha256(raw).hexdigest()
            data = decode_json(raw.decode("utf-8-sig"))
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            self.error("read_json", label, str(exc))
            return None
        if not isinstance(data, dict):
            self.error("object_expected", label, "Expected a JSON object.")
            return None
        return data

    def read_indexes(self, directories, wanted, sources):
        anchors = {}
        known_hashes = {}
        cache = {}
        for index, directory in enumerate(directories):
            filename = directory / "anchors.jsonl"
            label = "indexes[" + str(index) + "]/anchors.jsonl"
            manifest = None
            manifest_path = directory / "manifest.json"
            if manifest_path.is_file() or self.strict:
                manifest = self.read_object(manifest_path, "indexes[" + str(index) + "]/manifest.json")
            source_id = None
            if manifest is not None:
                source_id = manifest.get("source_id")
                digest = sha256_value(manifest.get("sha256"))
                if not has_text(source_id) or source_id not in sources:
                    self.error("index_source", label, "Index manifest source_id is absent from notes.sources.")
                else:
                    self.indexed_sources.add(source_id)
                    location, declared = sources[source_id]
                    expected = sha256_value(declared.get("sha256"))
                    if digest and expected and digest != expected:
                        self.error("source_sha256_mismatch", location + ".sha256", "Source hash disagrees with its index manifest.")
                    if digest:
                        known_hashes.setdefault(source_id, set()).add(digest)
                    elif self.strict:
                        self.error("index_source_hash_missing", label, "Index manifest has no valid source SHA-256.")
                    self.check_original(source_id, declared, location, manifest, directory, cache)
                    for part in manifest.get("sections", []) if isinstance(manifest.get("sections"), list) else []:
                        if not isinstance(part, dict) or not has_text(part.get("id")) or not has_text(part.get("start_anchor_id")):
                            if self.strict:
                                self.error("invalid_index_section", label, "Index section requires id and start_anchor_id.")
                            continue
                        key = (source_id, part["start_anchor_id"])
                        if key in self.source_sections and self.source_sections[key] != part:
                            self.error("index_section_conflict", label, "Multiple section records disagree at one source anchor.")
                        self.source_sections[key] = part
                    if manifest.get("status") != "success":
                        self.warn("index_not_full", label, "An index is partial or failed. Full original coverage is not proven.")
                expected_blob = sha256_value(manifest.get("anchors_sha256"))
                if expected_blob:
                    try:
                        if digest_file(filename) != expected_blob:
                            self.error("index_sha256_mismatch", label, "Anchor ledger bytes changed after indexing.")
                            continue
                    except OSError as exc:
                        self.error("read_index", label, str(exc))
                        continue
                elif self.strict:
                    self.error("index_sha256_missing", label, "Index manifest has no finalized anchor-ledger digest. Rebuild the index.")
            try:
                with filename.open(encoding="utf-8-sig") as source:
                    for number, line in enumerate(source, 1):
                        if not line.strip():
                            continue
                        pointer = label + ":" + str(number)
                        try:
                            record = decode_json(line)
                        except (ValueError, RecursionError) as exc:
                            self.error("invalid_index_row", pointer, str(exc))
                            continue
                        self.add_anchor(record, wanted, anchors, pointer, source_id)
            except (OSError, UnicodeError) as exc:
                self.error("read_index", label, str(exc))
        for source_id, (location, declaration) in sources.items():
            if len(known_hashes.get(source_id, ())) > 1:
                self.error("multiple_source_versions", location, "A source ID resolves to different original digests. Give versions separate IDs.")
            if source_id not in self.indexed_sources:
                self.check_original(source_id, declaration, location, None, cache)
        for source_id in sorted(self.original_overrides.keys() - sources.keys()):
            self.error("unknown_source_override", "sources", "Original-file override for undeclared source " + source_id + ".")
        return anchors

    def add_anchor(self, record, wanted, anchors, pointer, manifest_source):
        if not isinstance(record, dict) or not all((
            has_text(record.get("id")),
            has_text(record.get("source_id")),
            isinstance(record.get("locator"), dict) and bool(record["locator"]),
            isinstance(record.get("text"), str),
        )):
            self.error("invalid_anchor", pointer, "Anchor requires id, source_id, locator, and text.")
            return
        identifier = record["id"]
        if has_text(manifest_source) and record["source_id"] != manifest_source:
            self.error("index_anchor_source", pointer, "Anchor row belongs to a different source than its ledger manifest.")
            return
        if identifier not in wanted:
            return
        relevant = {key: record[key] for key in ("source_id", "locator", "text")}
        relevant.update({key: record[key] for key in ("section_id", "heading", "kind") if key in record})
        if identifier in anchors and anchors[identifier] != relevant:
            self.error("conflicting_anchor_id", pointer, "Anchor ID resolves to different records.")
            return
        anchors[identifier] = relevant

    def check_original(self, source_id, declared, location, manifest, directory, cache):
        expected = sha256_value(declared.get("sha256"))
        manifest = manifest or {}
        reference = expected or sha256_value(manifest.get("sha256"))
        path = self.original_overrides.get(source_id)
        if path is None:
            local_dir = self.input_path.parent if self.input_path is not None else Path.cwd()
            candidates = [(manifest.get("path"), directory or local_dir), (declared.get("path"), local_dir)]
            for value, root in candidates:
                if not has_text(value):
                    continue
                candidate = Path(value)
                if not candidate.is_absolute():
                    candidate = root / candidate
                try:
                    self.original_paths.add(candidate.resolve())
                    exists = candidate.is_file()
                except (OSError, ValueError, RuntimeError):
                    exists = False
                if path is None or exists:
                    path = candidate
                if exists:
                    break
        if not reference and not self.strict and source_id not in self.original_overrides:
            return
        if path is None:
            failure = self.error if self.strict and reference else self.warn
            failure("source_replay_unavailable", location, "No original file path for byte replay. Supply --source ID=PATH.")
            return
        try:
            path = path.resolve()
            self.original_paths.add(path)
            if path not in cache:
                cache[path] = digest_file(path)
            actual = cache[path]
        except (OSError, ValueError, RuntimeError) as exc:
            failure = self.error if (self.strict and reference) or source_id in self.original_overrides else self.warn
            failure("source_replay_unavailable", location, str(exc))
            return
        record = {"source_id": source_id, "sha256": actual, "status": "verified" if actual == reference else
                  "mismatch" if reference else "no_expected_digest"}
        if record not in self.source_replays:
            self.source_replays.append(record)
        if actual != reference and reference:
            self.error("source_bytes_changed", location, "Current original file bytes differ from the recorded source digest.")
        elif reference:
            self.original_digests[source_id] = actual

    def rows(self, document, key):
        values = document.get(key)
        if not isinstance(values, list):
            self.error("array_expected", key, "Expected an array.")
            return
        for index, value in enumerate(values):
            location = key + "[" + str(index) + "]"
            if not isinstance(value, dict):
                self.error("object_expected", location, "Expected a JSON object.")
                continue
            yield location, value

    def register_id(self, entry, key, seen, location):
        identifier = entry.get(key)
        if not has_text(identifier):
            self.error("invalid_id", location + "." + key, "Expected a nonempty identifier.")
            return None
        if identifier in seen:
            self.error("duplicate_id", location + "." + key, "Identifier must be unique.")
            return None
        return identifier

    def audit_sections(self, document, sources, anchors):
        sections = {}
        previous = {}
        previous_original = {}
        starts = set()
        indexed_by_source = {k[0] for k in self.source_sections}
        for location, section in self.rows(document, "sections"):
            identifier = self.register_id(section, "id", sections, location)
            if identifier is not None:
                sections[identifier] = (location, section)
            source_id = section.get("source_id")
            if not has_text(source_id) or source_id not in sources:
                self.error("unknown_source", location + ".source_id", "Source is not declared.")
                continue
            if not has_text(section.get("heading")):
                self.error("missing_heading", location + ".heading", "Expected a nonempty heading.")
            order = section.get("order")
            if type(order) is not int or order < (1 if self.strict else 0):
                self.error("invalid_order", location + ".order", "Expected a positive integer." if self.strict else
                           "Expected a nonnegative integer.")
            else:
                if source_id in previous and order <= previous[source_id]:
                    self.error("section_order", location + ".order", "Section order must increase within this source.")
                previous[source_id] = order
            start = section.get("start_anchor_id")
            canonical = self.source_sections.get((source_id, start)) if has_text(start) else None
            locator = section.get("start_locator")
            if "start_locator" in section and (not isinstance(locator, dict) or not locator):
                self.error("invalid_section_locator", location + ".start_locator", "Expected a nonempty locator object.")
            if start is not None:
                if not has_text(start) or start not in anchors:
                    self.error("unknown_section_anchor", location + ".start_anchor_id", "Section start is absent from the indexes.")
                elif anchors[start]["source_id"] != source_id:
                    self.error("section_anchor_source", location + ".start_anchor_id", "Section start belongs to another source.")
                else:
                    key = (source_id, start)
                    if key in starts:
                        self.error("duplicate_section_start", location + ".start_anchor_id", "Sections reuse the same original start.")
                    starts.add(key)
                    start_loc = anchors[start]["locator"]
                    if isinstance(locator, dict) and any(k in start_loc and not same_json_value(v, start_loc[k]) for k, v in locator.items()):
                        self.error("section_locator_mismatch", location + ".start_locator", "Coordinates contradict section start anchor.")
                    if locator is None:
                        locator = start_loc
            if canonical is not None:
                title = section.get("heading")
                expected_title = canonical.get("heading")
                if has_text(title) and has_text(expected_title) and canonical_text(title) != canonical_text(expected_title):
                    self.error("section_heading_mismatch", location + ".heading", "Preserve the original section heading from the index.")
                # A derived entry is a presentation choice, never a way to disown a known source ID.
                if identifier is not None:
                    self.section_links[identifier] = canonical
                canonical_order = canonical.get("order")
                coordinate = ("indexed", (canonical_order,)) if positive_int(canonical_order) else None
            else:
                coordinate = locator_order(locator)
                if self.strict:
                    inferred = section.get("inferred") is True
                    if not inferred and source_id in indexed_by_source:
                        self.error("original_section_unlinked", location, "Link an original section to its indexed start anchor.")
                    elif not inferred and start is None and coordinate is None and not manual_locator(locator):
                        self.error("section_locator_missing", location, "Original section requires a start anchor or a reproducible start locator.")
                    elif inferred and section.get("id") in {part["id"] for key, part in self.source_sections.items() if key[0] == source_id}:
                        self.error("original_section_unlinked", location, "A known original section ID cannot be reused as an unlinked inferred one.")
            last = previous_original.get(source_id)
            if coordinate is not None:
                if last and last[0] == coordinate[0] and last[1] > coordinate[1]:
                    self.error("original_section_order", location, "Section starts are out of source order.")
                previous_original[source_id] = coordinate
        parents = {}
        selected_by_original = {(sections[local][1].get("source_id"), part["id"]): local
                                for local, part in self.section_links.items()}
        for identifier, (location, section) in sections.items():
            parent_id = section.get("parent_id")
            indexed = self.section_links.get(identifier)
            indexed_parent = indexed.get("parent_id") if indexed is not None else None
            if has_text(indexed_parent):
                target = selected_by_original.get((section.get("source_id"), indexed_parent))
                if target and parent_id != target:
                    self.error("section_parent_mismatch", location + ".parent_id", "Hierarchy does not preserve the indexed parent.")
            if parent_id is None:
                continue
            if not has_text(parent_id) or parent_id not in sections:
                self.error("unknown_parent", location + ".parent_id", "Parent section is not declared.")
            elif sections[parent_id][1].get("source_id") != section.get("source_id"):
                self.error("parent_source", location + ".parent_id", "Parent belongs to another source.")
            else:
                parents[identifier] = parent_id
                p_order, child_order = sections[parent_id][1].get("order"), section.get("order")
                if type(p_order) is int and type(child_order) is int and p_order >= child_order:
                    self.error("section_parent_order", location + ".parent_id", "Parent must come before the child in source order.")
        visited = set()
        for identifier in parents:
            trail = set()
            current = identifier
            while current in parents and current not in visited and current not in trail:
                trail.add(current)
                current = parents[current]
            if current in trail:
                self.error("section_cycle", sections[current][0] + ".parent_id", "Section hierarchy is cyclic.")
            visited.update(trail)
        return sections

    def audit_evidence(self, entry, location, sources, anchors):
        source_id = entry.get("source_id")
        if not has_text(source_id) or source_id not in sources:
            self.error("unknown_source", location + ".source_id", "Source is not declared.")
            return None
        role = entry.get("role", "support")
        if not in_set(role, ROLES):
            self.error("invalid_role", location + ".role", "Allowed: " + ", ".join(sorted(ROLES)) + ".")
            return None
        if self.strict and "role" not in entry:
            self.error("missing_role", location + ".role", "Identify whether this is support, a condition, counterevidence, or context.")
        if entry.get("verification") == "manual":
            verified = self.audit_manual(entry, location, source_id)
            return {"identity": verified, "source_id": source_id, "role": role, "mode": "manual",
                    "locator": entry.get("locator")} if verified is not None else None
        if "verification" in entry and entry.get("verification") != "indexed":
            self.error("invalid_verification", location + ".verification", "Expected manual or indexed.")
            return None
        anchor_id = entry.get("anchor_id")
        if not has_text(anchor_id) or anchor_id not in anchors:
            self.error("unknown_anchor", location + ".anchor_id", "Anchor was not found in the supplied indexes.")
            return None
        record = anchors[anchor_id]
        if record["source_id"] != source_id:
            self.error("anchor_source", location + ".source_id", "Indexed anchor belongs to a different source.")
            return None
        indexed = record["locator"]
        if "locator" in entry:
            locator = entry["locator"]
            if not isinstance(locator, dict) or not locator:
                self.error("invalid_locator", location + ".locator", "Expected a nonempty locator object.")
                return None
            shared = sorted(locator.keys() & indexed.keys())
            for key in shared:
                if not same_json_value(locator[key], indexed[key]):
                    self.error("locator_mismatch", location + ".locator." + key, "Coordinate contradicts the indexed anchor.")
                    return None
            if not shared:
                self.warn("locator_uncompared", location + ".locator", "No coordinate was shared with the indexed anchor.")
            if self.strict and set(indexed) - set(locator):
                self.error("incomplete_locator", location + ".locator", "Copy all original index coordinates for replay.")
                return None
        elif self.strict:
            self.error("missing_locator", location, "Retain the original locator alongside the anchor ID.")
            return None
        quote = entry.get("quote")
        if not has_text(quote) or not canonical_text(quote):
            self.error("missing_quote", location + ".quote", "Expected a nonempty, verbatim excerpt.")
            return None
        if quote in record["text"]:
            self.checked_exact += 1
        elif canonical_text(quote) in canonical_text(record["text"]):
            self.checked_equivalent += 1
        else:
            self.error("quote_not_found", location + ".quote", "Excerpt was not found in the cited anchor.")
            return None
        self.checked_machine += 1
        return {"identity": locator_key(source_id, indexed), "source_id": source_id, "role": role,
                "mode": "indexed", "locator": indexed, "section_id": record.get("section_id"),
                "anchor_id": anchor_id}

    def audit_manual(self, entry, location, source_id):
        locator = entry.get("locator")
        if "anchor_id" in entry or not manual_locator(locator) or not has_text(entry.get("reason")):
            self.error(
                "invalid_manual_evidence", location,
                "Manual evidence needs a specific locator and reason, without an indexed anchor ID.",
            )
            return None
        if "quote" in entry and not has_text(entry["quote"]):
            self.error("invalid_manual_quote", location + ".quote", "Omit the excerpt when it cannot be transcribed.")
            return None
        self.manual_references += 1
        self.warn("manual_evidence", location, "Review this source location visually. No machine quote check was made.")
        return locator_key(source_id, locator)

    def audit_notes(self, document, sources, sections, anchors):
        seen = set()
        for location, note in self.rows(document, "notes"):
            self.notes_checked += 1
            identifier = self.register_id(note, "id", seen, location)
            if identifier is not None:
                seen.add(identifier)
            section_id = note.get("section_id")
            if not has_text(section_id) or section_id not in sections:
                self.error("unknown_section", location + ".section_id", "Section is not declared.")
                section = {}
                local_orig = None
            else:
                section = sections[section_id][1]
                local_orig = self.section_links.get(section_id, {}).get("id")
            if not in_set(note.get("field"), FIELDS):
                self.error("invalid_field", location + ".field", "Expected a documented note field.")
            if not has_text(note.get("statement")):
                self.error("missing_statement", location + ".statement", "Expected a nonempty statement.")
            state = note.get("state")
            if not in_set(state, STATES):
                self.error("invalid_state", location + ".state", "Expected a documented note state.")
            if "voice" in note and not in_set(note["voice"], VOICES):
                self.error("invalid_voice", location + ".voice", "Use author_statement, grounded_paraphrase, or reader_inference.")
            if "review" in note or self.strict and state in ("supported", "conflicting"):
                review = note.get("review")
                if not isinstance(review, dict) or not has_text(review.get("reason")):
                    self.error("semantic_review_missing", location + ".review",
                               "Record the Agent's actual judgment of scope, direction and support; this audit does not prove it.")
                else:
                    expected = {"supported": "aligned", "conflicting": "conflicting"}.get(state) if isinstance(state, str) else None
                    if expected and review.get("assessment") != expected:
                        self.error("semantic_review_status", location + ".review", "Evidence state conflicts with review assessment.")
                    else:
                        self.reviewed_notes += 1
            scoped = checked_scope(note.get("checked_scope"))
            if self.strict and state in ("not_reported", "not_applicable") and not scoped:
                self.error("absence_scope_missing", location + ".checked_scope", "Name the sections, supplement or task range actually checked.")
            for key in ("conditions", "terms"):
                if key in note and (not isinstance(note[key], list) or not all(has_text(x) for x in note[key])):
                    self.error("invalid_note_list", location + "." + key, "Expected a list of nonempty strings.")
            entries = note.get("evidence")
            if not isinstance(entries, list):
                self.error("array_expected", location + ".evidence", "Expected an array.")
                continue
            verified_entries = []
            for number, entry in enumerate(entries):
                location_evidence = location + ".evidence[" + str(number) + "]"
                if not isinstance(entry, dict):
                    self.error("object_expected", location_evidence, "Expected a JSON object.")
                    continue
                verified = self.audit_evidence(entry, location_evidence, sources, anchors)
                if verified is not None:
                    verified_entries.append(verified)
            supports = [e for e in verified_entries if e["role"] == "support"]
            counter = [e for e in verified_entries if e["role"] == "counterevidence"]
            conflict = bool(any(a["identity"] != b["identity"] for a in supports for b in counter))
            if state == "supported" and not supports:
                self.error("missing_support", location + ".evidence", "Supported notes need primary evidence; context or conditions alone are insufficient.")
            if state == "conflicting" and not conflict:
                distinct = len({e["identity"] for e in verified_entries})
                if self.strict or distinct < 2 or any("role" in e for e in entries if isinstance(e, dict)):
                    self.error("missing_conflict", location + ".evidence", "A conflict needs distinct support and counterevidence loci.")
                else:
                    self.warn("legacy_conflict", location + ".evidence", "Specify support and counterevidence roles for the two sides.")
            if state == "supported" and supports and section:
                from_source = [e for e in supports if e["source_id"] == section.get("source_id")]
                from_section = [e for e in from_source if e.get("section_id") in (None, local_orig)]
                if (not from_source or local_orig and not from_section) and not has_text(note.get("cross_section_reason")):
                    failure = self.error if self.strict else self.warn
                    failure("primary_evidence_outside_section", location, "Use evidence in the claimed section/source or justify the synthesis.")
            field = note.get("field")
            if in_set(field, CORE_FIELDS) and (
                state == "supported" and bool(supports) or
                state == "conflicting" and conflict or
                state in ("not_reported", "not_applicable") and scoped
            ):
                self.core_fields.add(field)

    def audit_sidecar(self, document, index_dirs):
        if document.get("schema_version") != "1.0":
            self.error("schema_version", "schema_version", 'Expected "1.0".')
        if not case_id_value(document.get("case_id")):
            self.error("invalid_case_id", "case_id", "Expected a nonempty string or integer case ID.")
        if not in_set(document.get("status"), STATUSES):
            self.error("invalid_status", "status", "Expected a documented run status.")
        for key in ("uncertainties", "change_log"):
            if not isinstance(document.get(key), list):
                self.error("array_expected", key, "Expected an array.")
        sources = {}
        for location, row in self.rows(document, "sources"):
            source_id = self.register_id(row, "source_id", sources, location)
            if source_id is not None:
                sources[source_id] = (location, row)
                if "sha256" in row and row["sha256"] is not None and sha256_value(row["sha256"]) is None:
                    self.error("invalid_source_sha256", location + ".sha256", "Expected a hexadecimal SHA-256 digest.")
        wanted = set()
        raw_notes = document.get("notes")
        if isinstance(raw_notes, list):
            for note in raw_notes:
                if isinstance(note, dict) and isinstance(note.get("evidence"), list):
                    for evidence in note["evidence"]:
                        if isinstance(evidence, dict) and has_text(evidence.get("anchor_id")):
                            wanted.add(evidence["anchor_id"])
        raw_sections = document.get("sections")
        if isinstance(raw_sections, list):
            wanted.update(row["start_anchor_id"] for row in raw_sections
                          if isinstance(row, dict) and has_text(row.get("start_anchor_id")))
        anchors = self.read_indexes(index_dirs, wanted, sources)
        cited = {record["source_id"] for k, record in anchors.items() if k in wanted}
        if isinstance(raw_notes, list):
            for note in raw_notes:
                if isinstance(note, dict) and isinstance(note.get("evidence"), list):
                    cited.update(e["source_id"] for e in note["evidence"]
                                 if isinstance(e, dict) and has_text(e.get("source_id")))
        if self.strict:
            for source_id, (location, row) in sources.items():
                if source_id in cited and not sha256_value(row.get("sha256")):
                    self.error("source_sha256_missing", location, "Every used source must retain the actual original digest.")
        sections = self.audit_sections(document, sources, anchors)
        self.audit_notes(document, sources, sections, anchors)
        if document.get("status") == "success" and (not self.notes_checked or not sources or not sections):
            self.error("empty_success", "status", "A successful run must have actual sources, sections, and notes.")
        if self.require_core:
            missing = CORE_FIELDS - self.core_fields
            if missing:
                block = self.error if document.get("status") == "success" else self.warn
                block("core_field_uncovered", "notes", "Uncovered whole-paper fields: " + ", ".join(sorted(missing)) + ".")

    def audit_result(self, case, result, sidecar):
        if not case_id_value(result.get("case_id")):
            self.error("invalid_case_id", "result.case_id", "Expected a nonempty string or integer case ID.")
        elif sidecar is not None and not same_json_value(result["case_id"], sidecar.get("case_id")):
            self.error("case_id_mismatch", "result.case_id", "Result and sidecar case IDs differ.")
        if not case_id_value(case.get("case_id")):
            self.warn("case_id_unavailable", "case.case_id", "Case file supplies no explicit case_id to compare.")
        elif not same_json_value(result.get("case_id"), case["case_id"]):
            self.error("case_id_mismatch", "result.case_id", "Result does not preserve case.case_id.")
        contract = case.get("output_contract")
        if contract is None:
            self.warn("contract_unavailable", "case.output_contract", "No explicit output_contract was supplied.")
            return
        schema = contract_schema(contract)
        if schema is None:
            self.warn("contract_not_machine_readable", "case.output_contract", "Review the original contract manually.")
            return
        self.check_schema(schema, result, "result")
        self.warn(
            "contract_scope", "case.output_contract",
            "Machine checks cover explicit required fields, supported JSON types, enum, const, and plain closed objects. "
            "Review other rules manually.",
        )

    def check_schema(self, schema, value, location):
        if not isinstance(schema, dict) or any(key in schema for key in ("$ref", "$dynamicRef", "$recursiveRef")):
            return
        expected = schema.get("type")
        expected = [expected] if isinstance(expected, str) else expected
        if isinstance(expected, list) and expected and all(in_set(v, SCHEMA_TYPES) for v in expected):
            self.contract_checks.add(location)
            if not any(type(value) in SCHEMA_TYPES[v] for v in expected):
                self.error("contract_type", location, "Expected " + " or ".join(expected) + ".")
                return
        options = schema.get("enum")
        if isinstance(options, list) and options:
            self.contract_checks.add(location)
            if not any(same_json_value(value, option) for option in options):
                self.error("contract_enum", location, "Value is outside the declared enum.")
        if "const" in schema:
            self.contract_checks.add(location)
            if not same_json_value(value, schema["const"]):
                self.error("contract_const", location, "Value differs from the declared constant.")
        if isinstance(value, dict):
            names = schema.get("required")
            if isinstance(names, list) and all(has_text(name) for name in names):
                for name in sorted(set(names)):
                    self.contract_checks.add(location + "." + name)
                    if name not in value:
                        self.error("contract_required", location + "." + name, "Required by the case output_contract.")
            properties = schema.get("properties")
            if (
                schema.get("additionalProperties") is False
                and not COMPLEX_OBJECT_SCHEMA.intersection(schema)
                and ("properties" not in schema or isinstance(properties, dict))
            ):
                self.contract_checks.add(location)
                known = properties.keys() if isinstance(properties, dict) else set()
                for name in sorted(value.keys() - known):
                    self.error("contract_additional_property", location + "." + name, "The schema disallows this field.")
            if isinstance(properties, dict):
                for name in sorted(properties.keys() & value.keys()):
                    self.check_schema(properties[name], value[name], location + "." + name)
        elif isinstance(value, list) and isinstance(schema.get("items"), dict) and "prefixItems" not in schema:
            for number, item in enumerate(value):
                self.check_schema(schema["items"], item, location + "[" + str(number) + "]")

    def report(self):
        return {
            "audit_version": "1.1",
            "passed": not self.errors,
            "input_file_sha256": self.input_file_sha256,
            "strict": self.strict,
            "require_core": self.require_core,
            "notes_checked": self.notes_checked,
            "machine_verified_references": self.checked_machine,
            "exact_excerpt_matches": self.checked_exact,
            "equivalent_excerpt_matches": self.checked_equivalent,
            "manual_review_references": self.manual_references,
            "semantic_review_recorded_notes": self.reviewed_notes,
            "semantic_entailment_checked_by_script": False,
            "verified_source_sha256": self.original_digests,
            "source_replays": self.source_replays,
            "core_fields_accounted_for": sorted(self.core_fields),
            "contract_checked_paths": sorted(self.contract_checks),
            "errors": self.errors,
            "warnings": self.warnings,
        }


def field_schema(value):
    if isinstance(value, dict):
        return value
    if in_set(value, SCHEMA_TYPES):
        return {"type": value}
    if has_text(value):
        alias = {"dict": "object", "list": "array", "str": "string", "int": "integer",
                 "float": "number", "bool": "boolean"}.get(value)
        if alias:
            return {"type": alias}
    return {}


def fields_form(fields):
    if isinstance(fields, dict):
        definitions = fields
    elif isinstance(fields, list):
        definitions = {}
        for entry in fields:
            if has_text(entry):
                name, definition = entry, {}
            elif isinstance(entry, dict) and any(has_text(entry.get(key)) for key in ("name", "field", "key")):
                name = next(entry[key] for key in ("name", "field", "key") if has_text(entry.get(key)))
                definition = entry
            else:
                return None
            if name in definitions:
                return None
            definitions[name] = definition
    else:
        return None
    if not definitions or not all(has_text(key) for key in definitions):
        return None
    return {
        "required": [name for name, entry in definitions.items()
                     if not isinstance(entry, dict) or entry.get("required") is not False],
        "properties": {name: field_schema(entry) for name, entry in definitions.items()},
    }


def contract_schema(contract):
    """Recognize unambiguous JSON Schema or a named field declaration."""
    if isinstance(contract, list):
        return fields_form(contract)
    if not isinstance(contract, dict):
        return None
    if isinstance(contract.get("schema"), dict):
        return contract_schema(contract["schema"])
    if "fields" in contract:
        schema = fields_form(contract["fields"])
        if schema is not None:
            known = contract.get("required")
            if isinstance(known, list):
                schema["required"] = list(dict.fromkeys(schema["required"] + [key for key in known if has_text(key)]))
            if contract.get("additionalProperties") is False:
                schema["additionalProperties"] = False
            return schema
    if "required_fields" in contract:
        schema = fields_form(contract["required_fields"])
        if schema is not None:
            return schema
    if any(key in contract for key in SCHEMA_ASSERTIONS):
        return contract
    # A plain field map is unambiguous if each value is an explicit type or
    # descriptor with JSON-type/required metadata.
    if contract and all(
        bool(field_schema(value)) and isinstance(value, str) or isinstance(value, dict)
        and (any(key in value for key in SCHEMA_ASSERTIONS) or type(value.get("required")) is bool)
        for value in contract.values()
    ):
        return fields_form(contract)
    return None


def write_report(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as target:
            temp_path = Path(target.name)
            target.write(text)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path, help="Notes sidecar JSON.")
    parser.add_argument("--index", type=Path, action="append", default=[],
                        help="Directory containing anchors.jsonl. Repeat for each source or part.")
    parser.add_argument("--case", type=Path, help="Original case JSON. Requires --result.")
    parser.add_argument("--result", type=Path, help="Platform result JSON. Requires --case.")
    parser.add_argument("--report", type=Path, help="Optional path for a copy of the JSON report.")
    parser.add_argument("--strict", action="store_true",
                        help="Require source replay, original anchors and explicit note review records for competition use.")
    parser.add_argument("--require-core", action="store_true",
                        help="Audit six core field categories for a whole-paper summary; omit for targeted tasks.")
    parser.add_argument("--source", action="append", default=[], metavar="ID=PATH",
                        help="Set the actual original file for a source when it has moved. May be repeated.")
    args = parser.parse_args(argv)
    if (args.case is None) != (args.result is None):
        parser.error("--case and --result must be supplied together")
    overrides = {}
    for entry in args.source:
        source_id, sep, path = entry.partition("=")
        if not sep or not has_text(source_id) or not has_text(path) or source_id in overrides:
            parser.error("--source must be ID=PATH, with unique source IDs")
        overrides[source_id] = Path(path)
    if args.report is not None:
        protected = [args.notes, args.case, args.result, *overrides.values()]
        for index in args.index:
            protected.extend([index / "anchors.jsonl", index / "manifest.json"])
        try:
            if args.report.resolve() in {path.resolve() for path in protected if path is not None}:
                parser.error("--report must not overwrite an input file")
        except (OSError, RuntimeError) as exc:
            parser.error("could not resolve report or input paths: " + str(exc))
    audit = Audit(args.strict, args.require_core, args.notes, overrides)
    notes = audit.read_object(args.notes, "notes_file")
    if notes is not None:
        audit.audit_sidecar(notes, args.index)
    if args.case is not None:
        case = audit.read_object(args.case, "case_file")
        result = audit.read_object(args.result, "result_file")
        if case is not None and result is not None:
            audit.audit_result(case, result, notes)
    report = json.dumps(audit.report(), ensure_ascii=True, indent=2) + "\n"
    sys.stdout.write(report)
    if args.report is not None:
        try:
            if args.report.resolve() in audit.original_paths:
                parser.error("--report must not overwrite an original source")
            write_report(args.report, report)
        except OSError as exc:
            print("Could not write audit report: " + str(exc), file=sys.stderr)
            return 2
    return 1 if audit.errors else 0


if __name__ == "__main__":
    sys.exit(main())
