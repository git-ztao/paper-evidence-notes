"""Page inspector: show how a single page was understood.

Used when a document reads wrong and the cause is not obvious: which lines,
which column each line landed in, how many cells a line breaks into, and what
role each line was given. Read-only, prints to stdout.

    python inspect_page.py --input paper.pdf --page 7
    python inspect_page.py --input paper.pdf --page 7 --cells
"""

import argparse
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import layout as ly                                     # noqa: E402
import tables as tb                                     # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="inspect one page")
    ap.add_argument("--input", required=True)
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument("--cells", action="store_true")
    ap.add_argument("--max", type=int, default=60)
    ap.add_argument("--tables", action="store_true",
                    help="show recovered table regions for this page")
    args = ap.parse_args(argv)
    if not os.path.exists(args.input):
        sys.stderr.write("input not found: %s\n" % args.input)
        return 2
    import pdfread
    doc = pdfread.PDFDocument(args.input)
    pages = doc.pages
    if not 1 <= args.page <= len(pages):
        sys.stderr.write("page %d out of range 1..%d\n" % (args.page, len(pages)))
        return 2
    page = pages[args.page - 1]
    raw = ly.build_lines(page)
    banned = {id(r) for line in raw if ly.caption_confidence(line.text) for r in line.runs}
    found, claimed = tb.detect(page, banned=banned)
    if args.tables:
        out0 = io.StringIO()
        out0.write("tables: %d (runs claimed: %d)\n" % (len(found), len(claimed)))
        for t in found:
            out0.write("  %dx%d %s %s bbox=%s\n" % (t["n_rows"], t["n_cols"],
                                  t["method"], t["confidence"], t["bbox"]))
            for row in t["rows"][:6]:
                out0.write("    %s\n" % row)
            for cell in t["cells"][:args.max]:
                out0.write("    R%dC%d %dx%d %s %r\n" %
                           (cell["row"], cell["column"], cell["rowspan"], cell["colspan"],
                            cell["bbox"], cell["text"]))
        sys.stdout.write(out0.getvalue())
    lines = ly.build_lines(page, skip_ids=claimed)
    ordered, gutter = ly.order_lines(lines, page.width)
    base = ly.body_size(lines)
    out = io.StringIO()
    out.write("page %d/%d  %.0fx%.0f  rot=%d  runs=%d lines=%d  base=%.1f\n"
              % (page.index, len(pages), page.width, page.height, page.rotate,
                 len(page.runs), len(lines), base))
    out.write("gutter: %s\n" % (("%.1f..%.1f" % gutter) if gutter else "none"))
    for note in page.notes:
        out.write("note: %s\n" % note)
    for line in ordered[:args.max]:
        role = ly.classify_line(line)
        cells = len(ly._cells_of_line(line)) if args.cells else 0
        out.write("col%d y=%7.1f x=%6.1f-%6.1f sz=%4.1f %s%s %s\n"
                  % (line.col, line.y, line.x0, line.x1, line.size,
                     role.ljust(9), ("  cells=%d" % cells) if args.cells else "",
                     line.text[:70]))
    sys.stdout.write(out.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main())
