"""Adapt named case outputs while preserving the original output contract and case ID."""
import re


def output_fields(contract):
    if not contract:
        return {}
    if isinstance(contract, str):
        return {contract: {}}
    if isinstance(contract, list):
        result = {}
        for entry in contract:
            if isinstance(entry, str):
                result[entry] = {}
            elif isinstance(entry, dict):
                field = entry.get("name") or entry.get("field") or entry.get("key")
                if field:
                    result[str(field)] = entry
                else:
                    result.update({k: v for k, v in entry.items()})
        return result
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            out = dict(contract["properties"])
            for name in contract.get("required", []):
                out.setdefault(name, {})
            return out
        if isinstance(contract.get("fields"), (list, dict)):
            result = output_fields(contract["fields"])
            result.update({k: v for k, v in contract.items() if k not in {"fields", "type", "description", "title", "$schema", "required"}})
            return result
        if contract.get("type") == "object" and isinstance(contract.get("required"), list):
            return {name: {} for name in contract["required"] if isinstance(name, str)}
        return dict(contract)
    return {}


def _type(descriptor):
    if isinstance(descriptor, dict):
        return _type(descriptor.get("type"))
    if isinstance(descriptor, list):
        return list(filter(None, (_type(x) for x in descriptor)))
    if not isinstance(descriptor, str):
        return None
    name = descriptor.strip().casefold()
    if re.fullmatch(r"array(?:\[[^\[\]]*\]|<[^<>]*>)?", name) or name == "list":
        return "array"
    return {"str": "string", "dict": "object", "int": "integer", "bool": "boolean", "float": "number"}.get(name, name) if name in {"str", "dict", "int", "bool", "float", "string", "object", "integer", "boolean", "number", "null"} else None


def _valid(kind, value):
    if isinstance(kind, list):
        return not kind or any(_valid(k, value) for k in kind)
    return {"string": isinstance(value, str), "array": isinstance(value, list), "object": isinstance(value, dict),
            "integer": type(value) is int, "number": type(value) in (int, float), "boolean": type(value) is bool,
            "null": value is None}.get(kind, True)


def aliases(base, kind, name):
    name = re.sub(r"[^a-z0-9]+", "_", re.sub(r"([a-z])([A-Z])", r"\1_\2", name)).strip("_").casefold()
    groups = {"manuscript": ("draft", "edited_manuscript", "revised_manuscript", "citation_manuscript", "manuscript_path", "manuscript_file", "editable_manuscript", "edited_text", "revised_text"),
              "bibliography": ("references", "reference_list", "normalized_references", "bibliography_path", "references_path", "references_file", "bibliography_file", "canonical_references"),
              "citation_map": ("citation_mapping", "citation_index", "citation_audit", "citation_checks", "claim_evidence", "evidence_map", "citation_trace", "citation_changes", "citation_report", "claim_source_map"),
              "change_log": ("changes", "change_records", "changelog", "edits", "revision_log", "diff"),
              "metadata_checks": ("verification", "source_verification", "source_checks", "reference_checks", "verification_report"),
              "deduplication": ("dedupe", "dedupe_log", "merge_history", "merge_decisions", "duplicate_resolution", "deduplication_report"),
              "uncertainty": ("uncertainties", "unresolved", "limitations", "issues", "unresolved_items", "manual_review"),
              "artifacts": ("files", "deliverables", "output_files"), "sources": ("source_map", "provenance", "source_locations"),
              "audit": ("checks", "validation", "validation_report"), "result": ("main_result", "output", "primary_output", "target_artifact"),
              "renumbering": ("renumber_map", "number_map", "citation_numbers", "renumbering_map", "numbering"),
              "status": ("run_status", "completion_status")}
    canonical = next((key for key, names in groups.items() if name == key or name in names), "")
    if kind == "string" or name.endswith(("_file", "_path")):
        strings = {"manuscript": base["manuscript"] if name.endswith("_text") else base["artifacts"].get("manuscript"),
                   "bibliography": base["artifacts"].get("bibliography"), "citation_map": base["artifacts"].get("audit"),
                   "audit": base["artifacts"].get("audit"), "change_log": base["artifacts"].get("audit"),
                   "result": base["artifacts"].get("manuscript"), "status": base["status"]}
        return strings.get(canonical)
    if canonical:
        return base.get(canonical)
    return None


def assemble(base, case, override):
    contract = case.get("output_contract")
    out = {**base, "case_id": case.get("case_id"), "output_contract": contract}
    if out["case_id"] is None:
        out["uncertainty"].append({"code": "case_id_missing", "detail": "input case JSON contains no case_id"})
    missing = []
    for name, desc in output_fields(contract).items():
        kind = _type(desc)
        # The scientific audit and runtime status cannot be replaced with manually asserted values.
        if name in {"case_id", "status", "sources", "uncertainty", "change_log", "output_contract"}:
            value = out.get(name)
        elif name in override:
            value = override[name]
        else:
            value = out.get(name)
            if name not in out or not _valid(kind, value):
                value = aliases(base, kind, name)
        if not _valid(kind, value) or value is None:
            missing.append({"code": "contract_field_unfilled", "field": name, "type": kind,
                            "detail": "use the real case format and map the actual result, or explain why it is unavailable"})
            if name not in {"case_id", "status", "sources", "uncertainty", "change_log", "output_contract"}:
                value = None
        out[name] = value
    out["uncertainty"].extend(missing)
    if out["uncertainty"] and out["status"] not in {"failed", "blocked"}:
        out["status"] = "partial"
    for name in ("run_status", "completion_status"):
        if name in out and out[name] is not None:
            out[name] = out["status"]
    return out
