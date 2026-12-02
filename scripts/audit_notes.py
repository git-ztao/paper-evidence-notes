#!/usr/bin/env python3
"""Check notes, source anchors, and explicit parts of a case output contract."""

import argparse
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
    "field", "cell", "json_pointer", "sheet", "appendix",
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
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.checked_machine = 0
        self.manual_references = 0
        self.contract_checks = set()

    def issue(self, severity, code, path, message):
        getattr(self, severity).append({"code": code, "path": path, "message": message})

    def error(self, code, path, message):
        self.issue("errors", code, path, message)

    def warn(self, code, path, message):
        self.issue("warnings", code, path, message)

    def read_object(self, path, label):
        try:
            data = decode_json(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            self.error("read_json", label, str(exc))
            return None
        if not isinstance(data, dict):
            self.error("object_expected", label, "Expected a JSON object.")
            return None
        return data

    def read_indexes(self, directories, wanted):
        anchors = {}
        for index, directory in enumerate(directories):
            filename = directory / "anchors.jsonl"
            label = "indexes[" + str(index) + "]/anchors.jsonl"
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
                        self.add_anchor(record, wanted, anchors, pointer)
            except (OSError, UnicodeError) as exc:
                self.error("read_index", label, str(exc))
        return anchors

    def add_anchor(self, record, wanted, anchors, pointer):
        if not isinstance(record, dict) or not all((
            has_text(record.get("id")),
            has_text(record.get("source_id")),
            isinstance(record.get("locator"), dict) and bool(record["locator"]),
            isinstance(record.get("text"), str),
        )):
            self.error("invalid_anchor", pointer, "Anchor requires id, source_id, locator, and text.")
            return
        identifier = record["id"]
        if identifier not in wanted:
            return
        relevant = {key: record[key] for key in ("source_id", "locator", "text")}
        if identifier in anchors and anchors[identifier] != relevant:
            self.error("conflicting_anchor_id", pointer, "Anchor ID resolves to different records.")
            return
        anchors[identifier] = relevant

    def check_source_hashes(self, directories, declared):
        if not declared:
            return
        candidate_hashes = {}
        for directory in directories:
            try:
                manifest = decode_json((directory / "manifest.json").read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError, ValueError, RecursionError):
                continue
            if not isinstance(manifest, dict):
                continue
            source_id = manifest.get("source_id")
            digest = sha256_value(manifest.get("sha256"))
            if has_text(source_id) and source_id in declared and digest:
                candidate_hashes.setdefault(source_id, set()).add(digest)
        for source_id, (location, expected) in declared.items():
            found = candidate_hashes.get(source_id, set())
            if len(found) == 1 and expected not in found:
                self.error("source_sha256_mismatch", location + ".sha256", "Source hash disagrees with its index manifest.")
            elif len(found) > 1:
                self.warn("multiple_source_versions", location + ".sha256", "Multiple index hashes use this source ID. Check the intended version.")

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

    def audit_sections(self, document, sources):
        sections = {}
        for location, section in self.rows(document, "sections"):
            identifier = self.register_id(section, "id", sections, location)
            if identifier is not None:
                sections[identifier] = (location, section)
            source_id = section.get("source_id")
            if not has_text(source_id) or source_id not in sources:
                self.error("unknown_source", location + ".source_id", "Source is not declared.")
            if not has_text(section.get("heading")):
                self.error("missing_heading", location + ".heading", "Expected a nonempty heading.")
            if type(section.get("order")) is not int or section["order"] < 0:
                self.error("invalid_order", location + ".order", "Expected a nonnegative integer.")
        parents = {}
        for identifier, (location, section) in sections.items():
            parent_id = section.get("parent_id")
            if parent_id is None:
                continue
            if not has_text(parent_id) or parent_id not in sections:
                self.error("unknown_parent", location + ".parent_id", "Parent section is not declared.")
            elif sections[parent_id][1].get("source_id") != section.get("source_id"):
                self.error("parent_source", location + ".parent_id", "Parent belongs to another source.")
            else:
                parents[identifier] = parent_id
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
        if "role" in entry and not in_set(entry["role"], ROLES):
            self.error("invalid_role", location + ".role", "Allowed: " + ", ".join(sorted(ROLES)) + ".")
        if entry.get("verification") == "manual":
            return self.audit_manual(entry, location, source_id)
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
        if "locator" in entry:
            locator = entry["locator"]
            if not isinstance(locator, dict) or not locator:
                self.error("invalid_locator", location + ".locator", "Expected a nonempty locator object.")
                return None
            indexed = record["locator"]
            shared = sorted(locator.keys() & indexed.keys())
            for key in shared:
                if type(locator[key]) is not type(indexed[key]) or locator[key] != indexed[key]:
                    self.error("locator_mismatch", location + ".locator." + key, "Coordinate contradicts the indexed anchor.")
                    return None
            if not shared:
                self.warn("locator_uncompared", location + ".locator", "No coordinate was shared with the indexed anchor.")
        quote = entry.get("quote")
        if not has_text(quote) or not canonical_text(quote):
            self.error("missing_quote", location + ".quote", "Expected a nonempty, verbatim excerpt.")
            return None
        if canonical_text(quote) not in canonical_text(record["text"]):
            self.error("quote_not_found", location + ".quote", "Excerpt was not found in the cited anchor.")
            return None
        self.checked_machine += 1
        return locator_key(source_id, record["locator"])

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
            identifier = self.register_id(note, "id", seen, location)
            if identifier is not None:
                seen.add(identifier)
            section_id = note.get("section_id")
            if not has_text(section_id) or section_id not in sections:
                self.error("unknown_section", location + ".section_id", "Section is not declared.")
            if not in_set(note.get("field"), FIELDS):
                self.error("invalid_field", location + ".field", "Expected a documented note field.")
            if not has_text(note.get("statement")):
                self.error("missing_statement", location + ".statement", "Expected a nonempty statement.")
            state = note.get("state")
            if not in_set(state, STATES):
                self.error("invalid_state", location + ".state", "Expected a documented note state.")
            entries = note.get("evidence")
            if not isinstance(entries, list):
                self.error("array_expected", location + ".evidence", "Expected an array.")
                continue
            locations = set()
            for number, entry in enumerate(entries):
                location_evidence = location + ".evidence[" + str(number) + "]"
                if not isinstance(entry, dict):
                    self.error("object_expected", location_evidence, "Expected a JSON object.")
                    continue
                verified = self.audit_evidence(entry, location_evidence, sources, anchors)
                if verified is not None:
                    locations.add(verified)
            if state == "supported" and not locations:
                self.error("missing_support", location + ".evidence", "Supported notes need a valid evidence record.")
            if state == "conflicting" and len(locations) < 2:
                self.error("missing_conflict", location + ".evidence", "Conflicting notes need two distinct source locations.")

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
        sources = set()
        source_hashes = {}
        for location, row in self.rows(document, "sources"):
            source_id = self.register_id(row, "source_id", sources, location)
            if source_id is not None:
                sources.add(source_id)
                digest = sha256_value(row.get("sha256"))
                if digest is not None:
                    source_hashes[source_id] = (location, digest)
        self.check_source_hashes(index_dirs, source_hashes)
        wanted = set()
        raw_notes = document.get("notes")
        if isinstance(raw_notes, list):
            for note in raw_notes:
                if isinstance(note, dict) and isinstance(note.get("evidence"), list):
                    for evidence in note["evidence"]:
                        if isinstance(evidence, dict) and has_text(evidence.get("anchor_id")):
                            wanted.add(evidence["anchor_id"])
        anchors = self.read_indexes(index_dirs, wanted)
        sections = self.audit_sections(document, sources)
        self.audit_notes(document, sources, sections, anchors)

    def audit_result(self, case, result, sidecar):
        if not case_id_value(result.get("case_id")):
            self.error("invalid_case_id", "result.case_id", "Expected a nonempty string or integer case ID.")
        elif sidecar is not None and result["case_id"] != sidecar.get("case_id"):
            self.error("case_id_mismatch", "result.case_id", "Result and sidecar case IDs differ.")
        if not case_id_value(case.get("case_id")):
            self.warn("case_id_unavailable", "case.case_id", "Case file supplies no explicit case_id to compare.")
        elif result.get("case_id") != case["case_id"]:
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
            "audit_version": "1.0",
            "passed": not self.errors,
            "machine_verified_references": self.checked_machine,
            "manual_review_references": self.manual_references,
            "contract_checked_paths": sorted(self.contract_checks),
            "errors": self.errors,
            "warnings": self.warnings,
        }


def field_schema(value):
    if isinstance(value, dict):
        return value
    if in_set(value, SCHEMA_TYPES):
        return {"type": value}
    return {}


def fields_form(fields):
    if isinstance(fields, dict):
        definitions = fields
    elif isinstance(fields, list):
        definitions = {}
        for entry in fields:
            if has_text(entry):
                name, definition = entry, {}
            elif isinstance(entry, dict) and has_text(entry.get("name")):
                name, definition = entry["name"], entry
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
        in_set(value, SCHEMA_TYPES) or isinstance(value, dict)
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
    args = parser.parse_args(argv)
    if (args.case is None) != (args.result is None):
        parser.error("--case and --result must be supplied together")
    if args.report is not None:
        protected = [args.notes, args.case, args.result]
        for index in args.index:
            protected.extend([index / "anchors.jsonl", index / "manifest.json"])
        try:
            if args.report.resolve() in {path.resolve() for path in protected if path is not None}:
                parser.error("--report must not overwrite an input file")
        except (OSError, RuntimeError) as exc:
            parser.error("could not resolve report or input paths: " + str(exc))
    audit = Audit()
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
            write_report(args.report, report)
        except OSError as exc:
            print("Could not write audit report: " + str(exc), file=sys.stderr)
            return 2
    return 1 if audit.errors else 0


if __name__ == "__main__":
    sys.exit(main())
