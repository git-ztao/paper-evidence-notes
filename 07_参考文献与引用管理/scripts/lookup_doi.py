"""Optionally snapshot DOI records from Crossref and DataCite; no manuscript text is sent."""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from library import doi, dump


def datacite(obj):
    d = obj["data"]["attributes"]
    creators = []
    for a in d.get("creators", []):
        if a.get("familyName"):
            creators.append({"family": a["familyName"], "given": a.get("givenName", "")})
        elif a.get("name"):
            creators.append({"literal": a["name"]})
    return {"DOI": d.get("doi"), "author": creators, "title": [x["title"] for x in d.get("titles", []) if x.get("title")],
            "year": d.get("publicationYear"), "publisher": d.get("publisher"), "URL": d.get("url"),
            "type": {"JournalArticle": "article-journal", "Dataset": "dataset", "Preprint": "preprint", "Book": "book", "Report": "report",
                     "ConferencePaper": "paper-conference"}.get(d.get("types", {}).get("resourceTypeGeneral"), "document")}


def fetch(value, timeout):
    trials = []
    escaped = quote(value, safe="/")
    for name, endpoint in (("Crossref", f"https://api.crossref.org/works/{escaped}"), ("DataCite", f"https://api.datacite.org/dois/{escaped}")):
        provenance = {"requested_doi": value, "endpoint": endpoint, "registry": name, "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        try:
            req = Request(endpoint, headers={"Accept": "application/json", "User-Agent": "CitationManagementSkill/1.0 (individual reference check)"})
            with urlopen(req, timeout=timeout) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ValueError("registry payload too large")
                payload = json.loads(raw)
                record = payload["message"] if name == "Crossref" else datacite(payload)
                if doi(record.get("DOI")) != value:
                    raise ValueError("registry DOI mismatch")
                return {**provenance, "lookup_status": "resolved", "http_status": response.status, "record": record, "raw_response": payload, "trials": trials}
        except HTTPError as exc:
            trial = {**provenance, "http_status": exc.code, "lookup_status": "registry_not_found" if exc.code == 404 else "registry_service_unavailable"}
        except (OSError, URLError, KeyError, ValueError, TypeError) as exc:
            trial = {**provenance, "lookup_status": "registry_service_unavailable", "detail": str(exc)}
        trials.append(trial)
    latest = trials[-1]
    state = "registry_not_found" if all(item["lookup_status"] == "registry_not_found" for item in trials) else "registry_service_unavailable"
    return {**latest, "lookup_status": state, "record": None, "trials": trials}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=6)
    parser.add_argument("doi", nargs="+")
    args = parser.parse_args()
    ids = list(dict.fromkeys(map(doi, args.doi)))
    if not ids or "" in ids or len(ids) > 20 or not 1 <= args.timeout <= 20:
        parser.error("use between 1 and 20 valid DOI strings and timeout in [1,20]")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for value in ids:
        rows.append(fetch(value, args.timeout))
        dump(args.out, {"results": rows})
        if len(rows) < len(ids):
            time.sleep(0.3)
    print(json.dumps({"resolved": sum(r["lookup_status"] == "resolved" for r in rows), "requested": len(ids)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
