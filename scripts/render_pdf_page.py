#!/usr/bin/env python3
"""Render a small selection of physical PDF pages to local PNGs for visual review."""

import argparse
import importlib
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from index_source import ExtractionError, file_sha256, parse_ranges, write_json


def mupdf_renderer(path, dpi, max_side):
    try:
        package = importlib.import_module("pymupdf")
    except ImportError:
        package = importlib.import_module("fitz")
    document = package.open(str(path))
    try:
        if document.needs_pass or document.is_encrypted:
            raise ExtractionError("encrypted_pdf", "The PDF requires credentials.")
        required = package.PDF_PERM_COPY | package.PDF_PERM_PRINT
        if document.metadata.get("encryption") and document.permissions & required != required:
            raise ExtractionError("permission_restricted_pdf", "The PDF restricts copying or printing.")

        def create(page_number, output):
            page = document[page_number - 1]
            largest_point_size = max(page.rect.width, page.rect.height)
            if not math.isfinite(largest_point_size) or largest_point_size <= 0:
                raise ValueError("Invalid PDF page dimensions.")
            scale = min(dpi / 72, (max_side - 1) / largest_point_size)
            pixmap = page.get_pixmap(matrix=package.Matrix(scale, scale), alpha=False)
            pixmap.set_dpi(max(1, round(72 * scale)), max(1, round(72 * scale)))
            pixmap.save(str(output))

        return document.page_count, str(getattr(package, "VersionBind", "unknown")), create, document.close
    except Exception:
        document.close()
        raise


def poppler_renderer(path, dpi, max_side, timeout):
    info = shutil.which("pdfinfo")
    ppm = shutil.which("pdftoppm")
    if not info or not ppm:
        raise ImportError("Poppler requires pdfinfo and pdftoppm on PATH.")

    def run(arguments):
        return subprocess.run(arguments, capture_output=True, check=False, timeout=timeout)

    def pdfinfo(arguments):
        result = run([info, *arguments, str(path)])
        if result.returncode:
            if "password" in result.stderr.decode("utf-8", "replace").lower():
                raise ExtractionError("encrypted_pdf", "The PDF requires credentials.")
            raise RuntimeError(f"pdfinfo exited {result.returncode}")
        return result.stdout.decode("utf-8", "replace")

    metadata = pdfinfo([])
    if re.search(r"^Encrypted:\s*yes[^\r\n]*(?:copy|print):no\b", metadata, re.I | re.M):
        raise ExtractionError("permission_restricted_pdf", "The PDF restricts copying or printing.")
    count = re.search(r"^Pages:\s*(\d+)\b", metadata, re.M)
    if not count:
        raise RuntimeError("pdfinfo did not report the physical page count")
    version_result = run([ppm, "-v"])
    version = re.search(rb"version\s+([\w.-]+)", version_result.stderr + version_result.stdout)

    def create(page_number, output):
        page = str(page_number)
        dimensions = pdfinfo(["-f", page, "-l", page])
        size = re.search(r"^Page(?:\s+\d+)?\s+size:\s+([\d.]+)\s+x\s+([\d.]+)\s+pts", dimensions, re.M)
        largest = max(float(size[1]), float(size[2])) if size else None
        pixels = min(max_side, math.ceil(largest * dpi / 72)) if largest and math.isfinite(largest) else max_side
        result = run([ppm, "-f", page, "-l", page, "-cropbox", "-scale-to", str(pixels),
                      "-png", "-singlefile", str(path), str(output.with_suffix(""))])
        if result.returncode:
            raise RuntimeError(f"pdftoppm exited {result.returncode}")

    return int(count[1]), version[1].decode("ascii", "replace") if version else "unknown", create, lambda: None


def png_dimensions(path):
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("Renderer did not produce a PNG with a valid header.")
    return struct.unpack(">II", header[16:24])


def open_renderer(path, manifest, args):
    backends = {
        "pymupdf": lambda: mupdf_renderer(path, args.dpi, args.max_side),
        "poppler": lambda: poppler_renderer(path, args.dpi, args.max_side, args.timeout),
    }
    for name in backends if args.backend == "auto" else [args.backend]:
        try:
            count, version, create, close = backends[name]()
        except ExtractionError:
            manifest["backend"] = name
            raise
        except Exception as error:
            manifest["warnings"].append({"code": "renderer_open_failed", "backend": name,
                                         "detail": f"{type(error).__name__}: {str(error)[:200]}"})
        else:
            manifest.update(backend=name, backend_version=version)
            return count, create, close
    raise ExtractionError("no_pdf_renderer", "No available requested backend could open the PDF.")


def render(args, pages):
    source, output = args.input.resolve(), args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    manifest = {"schema_version": 1, "source": str(source), "source_sha256": None, "total_pages": None,
                "backend": None, "backend_version": None, "requested_pages": pages, "requested_dpi": args.dpi,
                "max_side_px": args.max_side, "rendered": [], "warnings": [], "status": "unreadable"}
    try:
        if not source.is_file():
            raise ExtractionError("source_missing", "PDF source file was not found.", "missing")
        if source.suffix.lower() != ".pdf":
            raise ExtractionError("expected_pdf", "This helper only opens a PDF file.")
        if source.stat().st_size > 128 * 1024 * 1024:
            raise ExtractionError("input_size_limit", "PDF exceeds the 128 MiB input limit.")
        manifest["source_sha256"] = file_sha256(source)
        count, create, close = open_renderer(source, manifest, args)
        manifest["total_pages"] = count
        try:
            with tempfile.TemporaryDirectory(prefix="render-", dir=output) as raw:
                temporary = Path(raw)
                for number in pages:
                    if number > count:
                        manifest["warnings"].append({"code": "page_outside_source", "page": number})
                        continue
                    name = f"page-{number:04d}.png"
                    staged = temporary / name
                    try:
                        create(number, staged)
                        width, height = png_dimensions(staged)
                        if not (0 < width <= args.max_side and 0 < height <= args.max_side):
                            raise ValueError("Rendered page exceeds the configured size.")
                        digest = file_sha256(staged)
                        staged.replace(output / name)
                        manifest["rendered"].append({"page": number, "file": name, "width_px": width,
                                                     "height_px": height, "sha256": digest})
                    except Exception as error:
                        manifest["warnings"].append({"code": "page_render_failed", "page": number,
                                                     "detail": f"{type(error).__name__}: {str(error)[:200]}"})
        finally:
            close()
        if manifest["rendered"]:
            manifest["status"] = "success" if len(manifest["rendered"]) == len(pages) else "partial"
    except ExtractionError as error:
        manifest["status"] = error.status
        manifest["warnings"].append({"code": error.code, "detail": str(error)})
    write_json(output / "render-manifest.json", manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--pages", required=True, help="One to eight physical pages, e.g. 1,3-4.")
    parser.add_argument("--dpi", type=int, default=160)
    parser.add_argument("--max-side", type=int, default=2400, help="Maximum image side in pixels.")
    parser.add_argument("--backend", choices=("auto", "pymupdf", "poppler"), default="auto")
    parser.add_argument("--timeout", type=int, default=15, help="Seconds per native Poppler command.")
    args = parser.parse_args()
    if not (72 <= args.dpi <= 320 and 800 <= args.max_side <= 3600 and 1 <= args.timeout <= 60):
        parser.error("Use DPI 72–320, max-side 800–3600 px, and timeout 1–60 s.")
    try:
        ranges = parse_ranges(args.pages)
        count = sum(b - a + 1 for a, b in ranges)
        if not 1 <= count <= 8:
            raise ValueError("Select between one and eight physical pages per run.")
        pages = [page for first, last in ranges for page in range(first, last + 1)]
        manifest = render(args, pages)
    except (OSError, ValueError) as error:
        parser.exit(2, f"render_pdf_page: {error}\n")
    result = {key: manifest[key] for key in ("status", "backend", "rendered", "warnings")}
    result["manifest"] = str(args.out.resolve() / "render-manifest.json")
    print(json.dumps(result, ensure_ascii=True))
    return 0 if manifest["rendered"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
