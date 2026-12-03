#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent Crossref metadata retrieval for the citation Skill.

The module uses only the Python standard library.  It does not use API keys,
credentials, or a ``mailto`` identity.  Successful responses are cached as raw
JSON below the caller-supplied work directory and reused with their original
UTC retrieval timestamp.

Commands:
    python scripts/metadata.py fetch --input LIBRARY --work WORK [--timeout 12]
    python scripts/metadata.py fetch --input LIBRARY --work WORK --offline
    python scripts/metadata.py selftest

``fetch`` writes ``metadata_snapshot.json`` and ``evidence_registry.json`` even
when some or all Crossref requests fail.  Records without a DOI and failed
requests remain explicitly unverified; no metadata is inferred for them.
"""
from __future__ import annotations

import sys

# Importing citation_core must not create __pycache__ in the Skill directory.
sys.dont_write_bytecode = True

import argparse
import hashlib
import json
import math
import socket
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from citation_core import CitationError, clean_doi, load_library, make_record


CROSSREF_WORKS_URL = "https://api.crossref.org/works/"
MAX_WORKERS = 4
CACHE_VERSION = 1

# Crossref types are retained separately as crossref_type.  This mapping only
# supplies the unified citation_core entry_type; ambiguous dissertations are
# not silently labelled as either PhD or Masters theses.
ENTRY_TYPE_MAP = {
    "journal-article": "article",
    "magazine-article": "article",
    "newspaper-article": "article",
    "proceedings-article": "inproceedings",
    "book": "book",
    "monograph": "book",
    "edited-book": "book",
    "reference-book": "book",
    "book-chapter": "incollection",
    "book-section": "incollection",
    "reference-entry": "incollection",
    "dissertation": "thesis",
    "report": "techreport",
}


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _first_text(value: Any) -> str:
    direct = _text(value)
    if direct:
        return direct
    if isinstance(value, list):
        for item in value:
            text = _text(item)
            if text:
                return text
    return ""


def _concise_error(error: BaseException) -> str:
    """Return a single-line, honest error without a traceback."""
    return " ".join(str(error).split()) or error.__class__.__name__


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def crossref_url(doi: str) -> str:
    """Build a Crossref works URL with the complete DOI path-quoted."""
    normalized = clean_doi(doi)
    return CROSSREF_WORKS_URL + urllib.parse.quote(normalized, safe="")


def _issued_year(message: dict[str, Any]) -> str:
    issued = message.get("issued")
    if not isinstance(issued, dict):
        return ""
    date_parts = issued.get("date-parts")
    if not isinstance(date_parts, list) or not date_parts:
        return ""
    first = date_parts[0]
    if not isinstance(first, list) or not first:
        return ""
    year = first[0]
    if isinstance(year, int) and not isinstance(year, bool):
        return str(year)
    return _text(year)


def _ordered_authors(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    authors: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        family = _text(item.get("family"))
        given = _text(item.get("given"))
        literal = _first_text(item.get("name")) or _first_text(item.get("literal"))
        if family and given:
            name = f"{family}, {given}"
        else:
            name = family or given or literal
        if name:
            authors.append(name)
    return authors


def parse_crossref_message(
    message: dict[str, Any], doi: str, url: str, retrieved_at: str
) -> dict[str, Any]:
    """Convert a Crossref ``message`` object to the unified record model.

    This function is deliberately offline and side-effect free so it can be
    unit tested with a supplied or synthetic message.  ``url`` is the actual
    Crossref source URL.  The work's own Crossref ``URL`` is retained in the
    normal record ``url`` field, while the API source URL is also available as
    ``source_url``.  Missing source fields remain empty.
    """
    if not isinstance(message, dict):
        raise ValueError("Crossref message must be a JSON object")

    requested_doi = clean_doi(doi)
    response_doi = clean_doi(message.get("DOI") or message.get("doi"))
    resolved_doi = response_doi or requested_doi
    crossref_type = _text(message.get("type"))
    source_url = _text(url)
    work_url = _first_text(message.get("URL") or message.get("url")) or source_url
    source_id = f"crossref:{resolved_doi}" if resolved_doi else "crossref"

    fields = {
        "id": source_id,
        "entry_type": ENTRY_TYPE_MAP.get(crossref_type, "misc"),
        "title": _first_text(message.get("title")),
        "authors": _ordered_authors(message.get("author")),
        "year": _issued_year(message),
        "venue": _first_text(message.get("container-title")),
        "volume": _first_text(message.get("volume")),
        "issue": _first_text(message.get("issue")),
        "pages": _first_text(message.get("page")),
        "doi": resolved_doi,
        "url": work_url,
    }
    record = make_record(fields)
    record.update(
        {
            "crossref_type": crossref_type,
            "source_id": source_id,
            "source_url": source_url,
            "retrieved_at": _text(retrieved_at),
            "independent": True,
        }
    )
    return record


def _parse_response(raw_text: str, doi: str, url: str, retrieved_at: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Crossref returned invalid JSON: {exc.msg}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
        raise ValueError("Crossref response does not contain a message object")
    message = payload["message"]
    returned_doi = clean_doi(message.get("DOI") or message.get("doi"))
    requested_doi = clean_doi(doi)
    if returned_doi and requested_doi and returned_doi != requested_doi:
        raise ValueError(
            f"Crossref response DOI {returned_doi!r} does not match requested DOI {requested_doi!r}"
        )
    return parse_crossref_message(message, doi, url, retrieved_at)


def _cache_paths(raw_dir: Path, doi: str) -> tuple[Path, Path]:
    digest = hashlib.sha256(clean_doi(doi).encode("utf-8")).hexdigest()
    return raw_dir / f"{digest}.json", raw_dir / f"{digest}.meta.json"


def _read_cache(raw_dir: Path, doi: str, url: str) -> tuple[dict[str, Any], str, str]:
    raw_path, meta_path = _cache_paths(raw_dir, doi)
    metadata_text = meta_path.read_text(encoding="utf-8")
    cache_meta = json.loads(metadata_text)
    if not isinstance(cache_meta, dict):
        raise ValueError("cache provenance is not an object")
    if cache_meta.get("cache_version") != CACHE_VERSION:
        raise ValueError("unsupported cache version")
    if clean_doi(cache_meta.get("doi")) != clean_doi(doi) or cache_meta.get("url") != url:
        raise ValueError("cache provenance does not match the requested DOI and URL")
    retrieved_at = _text(cache_meta.get("retrieved_at"))
    if not retrieved_at:
        raise ValueError("cache provenance has no retrieved_at timestamp")
    # Decoding bytes directly avoids universal-newline changes to cached raw JSON.
    raw_text = raw_path.read_bytes().decode("utf-8")
    metadata = _parse_response(raw_text, doi, url, retrieved_at)
    return metadata, raw_text, retrieved_at


def _write_cache(raw_dir: Path, doi: str, url: str, retrieved_at: str, raw_text: str) -> None:
    raw_path, meta_path = _cache_paths(raw_dir, doi)
    raw_path.write_bytes(raw_text.encode("utf-8"))
    cache_meta = {
        "cache_version": CACHE_VERSION,
        "doi": clean_doi(doi),
        "url": url,
        "retrieved_at": retrieved_at,
    }
    meta_path.write_text(
        json.dumps(cache_meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _failure(doi: str, url: str, error: str) -> dict[str, Any]:
    return {
        "ok": False,
        "doi": clean_doi(doi),
        "url": url,
        "metadata": None,
        "raw_text": "",
        "retrieved_at": "",
        "from_cache": False,
        "warning": "",
        "error": error,
    }


def _fetch_one(doi: str, raw_dir: Path, timeout: float, allow_network: bool = True) -> dict[str, Any]:
    """Retrieve one DOI, preferring a valid deterministic cache entry."""
    normalized = clean_doi(doi)
    url = crossref_url(normalized)
    cache_error = ""
    try:
        metadata, raw_text, retrieved_at = _read_cache(raw_dir, normalized, url)
        return {
            "ok": True,
            "doi": normalized,
            "url": url,
            "metadata": metadata,
            "raw_text": raw_text,
            "retrieved_at": retrieved_at,
            "from_cache": True,
            "warning": "",
            "error": "",
        }
    except (OSError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        cache_error = _concise_error(exc)

    if not allow_network:
        detail = f" ({cache_error})" if cache_error else ""
        return _failure(
            normalized,
            url,
            f"No valid cached Crossref response is available and network access is disabled{detail}.",
        )

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "citation-skill-metadata/1.0",
        },
        method="GET",
    )
    try:
        # The explicit timeout applies to every network operation performed by
        # urlopen; no global socket default or credential helper is used.
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw_bytes = response.read()
        raw_text = raw_bytes.decode("utf-8")
        retrieved_at = _utc_now()
        metadata = _parse_response(raw_text, normalized, url, retrieved_at)
    except urllib.error.HTTPError as exc:
        reason = _text(str(exc.reason)) or "HTTP error"
        return _failure(normalized, url, f"Crossref HTTP {exc.code}: {reason}")
    except urllib.error.URLError as exc:
        return _failure(normalized, url, f"Crossref network error: {_concise_error(exc.reason)}")
    except (socket.timeout, TimeoutError):
        return _failure(normalized, url, f"Crossref request timed out after {timeout:g} seconds")
    except UnicodeDecodeError as exc:
        return _failure(normalized, url, f"Crossref response is not UTF-8: {_concise_error(exc)}")
    except (ValueError, OSError) as exc:
        return _failure(normalized, url, f"Crossref response unavailable: {_concise_error(exc)}")
    except Exception as exc:  # A worker failure must not produce a CLI traceback.
        return _failure(
            normalized,
            url,
            f"Unexpected Crossref retrieval error ({exc.__class__.__name__}): {_concise_error(exc)}",
        )

    warning = ""
    try:
        _write_cache(raw_dir, normalized, url, retrieved_at, raw_text)
    except OSError as exc:
        # The retrieved evidence is still usable in this run, but failure to
        # cache is reported rather than silently claiming durable caching.
        warning = f"Retrieved response could not be cached: {_concise_error(exc)}"
    return {
        "ok": True,
        "doi": normalized,
        "url": url,
        "metadata": metadata,
        "raw_text": raw_text,
        "retrieved_at": retrieved_at,
        "from_cache": False,
        "warning": warning,
        "error": "",
    }


def _dump(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def fetch_metadata(
    input_path: str | Path,
    work_dir: str | Path,
    timeout: float = 12.0,
    allow_network: bool = True,
) -> tuple[dict[str, Any], int]:
    """Fetch unique DOI metadata and write the snapshot and evidence registry.

    At most four requests run concurrently.  Results and registries are emitted
    in input/DOI-first-appearance order, not thread-completion order.  Exit
    status is zero exactly when every DOI-bearing input record has retrieved
    metadata (including deterministic cache reuse); otherwise it is two.
    """
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive finite number")

    records = load_library(Path(input_path))
    work = Path(work_dir)
    raw_dir = work / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    normalized_dois = [clean_doi(record.get("doi")) for record in records]
    unique_dois = list(dict.fromkeys(doi for doi in normalized_dois if doi))
    results: dict[str, dict[str, Any]] = {}
    if unique_dois:
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(unique_dois))) as executor:
            futures = {
                doi: executor.submit(_fetch_one, doi, raw_dir, timeout, allow_network)
                for doi in unique_dois
            }
            # Iterating unique_dois, rather than as_completed, makes output
            # ordering independent of network timing.
            for doi in unique_dois:
                results[doi] = futures[doi].result()

    verification: list[dict[str, Any]] = []
    for index, (record, doi) in enumerate(zip(records, normalized_dois), 1):
        record_id = _text(str(record.get("id") or "")) or f"record-{index:04d}"
        base = {"record_id": record_id, "doi": doi}
        if not doi:
            verification.append(
                {
                    **base,
                    "status": "unverified",
                    "reason": "Record has no DOI; no Crossref lookup was attempted.",
                    "source_id": "",
                    "source_url": "",
                    "retrieved_at": "",
                    "from_cache": False,
                }
            )
            continue
        result = results[doi]
        if not result["ok"]:
            verification.append(
                {
                    **base,
                    "status": "unverified",
                    "reason": result["error"],
                    "source_id": "",
                    "source_url": result["url"],
                    "retrieved_at": "",
                    "from_cache": False,
                }
            )
            continue
        metadata = result["metadata"]
        reason = (
            "Reused the cached raw Crossref response with its original retrieval timestamp."
            if result["from_cache"]
            else "Retrieved the Crossref response and converted its supplied fields."
        )
        if result["warning"]:
            reason += " " + result["warning"]
        verification.append(
            {
                **base,
                "status": "retrieved",
                "reason": reason,
                "source_id": metadata["source_id"],
                "source_url": result["url"],
                "retrieved_at": result["retrieved_at"],
                "from_cache": result["from_cache"],
            }
        )

    successful_results = [results[doi] for doi in unique_dois if results[doi]["ok"]]
    snapshot = {
        "schema_version": "1.0",
        "notice": (
            "Only verification entries with status retrieved have independent Crossref metadata. "
            "Missing DOIs, HTTP errors, network failures, and malformed responses remain unverified."
        ),
        "records": [result["metadata"] for result in successful_results],
        "verification": verification,
    }
    evidence_registry = {
        "schema_version": "1.0",
        "sources": [
            {
                "source_id": result["metadata"]["source_id"],
                "url": result["url"],
                "retrieved_at": result["retrieved_at"],
                "independent": True,
                "raw": result["raw_text"],
                "metadata": result["metadata"],
            }
            for result in successful_results
        ],
    }

    # These writes intentionally occur after all worker errors have been
    # converted to unverified statuses, so partial results are always durable.
    _dump(work / "metadata_snapshot.json", snapshot)
    _dump(work / "evidence_registry.json", evidence_registry)

    for doi in unique_dois:
        result = results[doi]
        if not result["ok"]:
            print(f"Crossref {doi}: {result['error']}", file=sys.stderr)
        elif result["warning"]:
            print(f"Crossref {doi}: {result['warning']}", file=sys.stderr)

    doi_verification = [item for item in verification if item["doi"]]
    all_doi_retrieved = all(item["status"] == "retrieved" for item in doi_verification)
    summary = {
        "metadata_snapshot": "metadata_snapshot.json",
        "evidence_registry": "evidence_registry.json",
        "records": len(records),
        "doi_records": len(doi_verification),
        "unique_dois": len(unique_dois),
        "retrieved_records": sum(item["status"] == "retrieved" for item in verification),
        "unverified_records": sum(item["status"] == "unverified" for item in verification),
        "cache_hits": sum(item.get("from_cache", False) for item in verification),
        "evidence_sources": len(evidence_registry["sources"]),
        "all_doi_records_retrieved": all_doi_retrieved,
    }
    return summary, 0 if all_doi_retrieved else 2


def selftest() -> dict[str, Any]:
    """Run deterministic offline checks against an embedded synthetic message."""
    synthetic_message = {
        "DOI": "10.0000/SYNTHETIC.METADATA",
        "type": "journal-article",
        "title": ["Synthetic Crossref Metadata Conversion"],
        "author": [
            {"given": "Alice", "family": "Example", "sequence": "first"},
            {"given": "Bob", "family": "Sample", "sequence": "additional"},
            {"name": "Synthetic Research Consortium"},
        ],
        "issued": {"date-parts": [[2024, 5, 17]]},
        "container-title": ["Journal of Synthetic Examples"],
        "volume": "12",
        "issue": "3",
        "page": "101-115",
        "URL": "https://doi.org/10.0000/synthetic.metadata",
        "abstract": "Synthetic test data only; no real publication or network retrieval is claimed.",
    }
    api_url = "https://api.crossref.org/works/10.0000%2Fsynthetic.metadata"
    retrieved_at = "2024-05-18T01:02:03Z"
    record = parse_crossref_message(synthetic_message, "10.0000/synthetic.metadata", api_url, retrieved_at)

    checks = {
        "title": record["title"] == "Synthetic Crossref Metadata Conversion",
        "ordered_authors": record["authors"]
        == ["Example, Alice", "Sample, Bob", "Synthetic Research Consortium"],
        "issued_year": record["year"] == "2024",
        "container_title": record["venue"] == "Journal of Synthetic Examples",
        "volume_issue_pages": (record["volume"], record["issue"], record["pages"])
        == ("12", "3", "101-115"),
        "doi_normalization": record["doi"] == "10.0000/synthetic.metadata",
        "work_url": record["url"] == "https://doi.org/10.0000/synthetic.metadata",
        "type_conversion": record["entry_type"] == "article"
        and record["crossref_type"] == "journal-article",
        "independent_provenance": record["source_id"] == "crossref:10.0000/synthetic.metadata"
        and record["source_url"] == api_url
        and record["retrieved_at"] == retrieved_at
        and record["independent"] is True,
        "complete_doi_quoting": crossref_url("10.1234/A B/C?").endswith(
            "10.1234%2Fa%20b%2Fc%3F"
        ),
        "missing_fields_stay_empty": parse_crossref_message(
            {"title": [], "author": None, "issued": {}, "type": "unlisted-type"},
            "",
            "",
            "",
        )["year"]
        == "",
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise AssertionError("Offline selftest failed: " + ", ".join(failed))
    return {
        "selftest": "passed",
        "checks": len(checks),
        "network_used": False,
        "synthetic_example": True,
    }


def _positive_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timeout must be a number") from exc
    if not math.isfinite(timeout) or timeout <= 0:
        raise argparse.ArgumentTypeError("timeout must be positive and finite")
    return timeout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch_parser = subparsers.add_parser("fetch", help="retrieve DOI metadata from Crossref or cache")
    fetch_parser.add_argument("--input", required=True, help="BibTeX, RIS, JSON, or numbered library")
    fetch_parser.add_argument("--work", required=True, help="work directory for outputs and raw cache")
    fetch_parser.add_argument("--timeout", type=_positive_timeout, default=12.0, help="network timeout in seconds")
    fetch_parser.add_argument(
        "--offline",
        action="store_true",
        help="use valid cached responses only; never attempt network access",
    )
    subparsers.add_parser("selftest", help="run embedded synthetic offline checks")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "selftest":
        try:
            result = selftest()
        except AssertionError as exc:
            print(_concise_error(exc), file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0

    try:
        summary, exit_code = fetch_metadata(
            args.input,
            args.work,
            timeout=args.timeout,
            allow_network=not args.offline,
        )
    except (CitationError, OSError, ValueError) as exc:
        print(f"metadata: {_concise_error(exc)}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
