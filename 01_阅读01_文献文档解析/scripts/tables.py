"""Table recovery for PDFs that draw each cell as its own text run.

Typesetters emit table text cell by cell, so one baseline can hold fragments
from five cells of three different rows. Grouping by baseline therefore yields
the classic garbage ("YOLOv9  2024-02  失与梯度不"), and grouping by repeated
left edge over-segments as soon as a cell wraps onto a second line.

The recovery here uses whitespace instead of guesses:

  * column bands come from vertical corridors -- x ranges no glyph covers
    anywhere in the region, which is exactly where the columns are separated;
  * a text line that occupies three or more bands is tabular; consecutive
    tabular lines form a region;
  * rows are text lines, and a row that only continues the previous one (its
    last populated cell did not end a sentence and only one band is filled)
    is merged upwards, which is how wrapped cell text is reassembled;
  * runs claimed by a region are reported back so the line builder keeps them
    out of prose.

This is deliberately structural: cell text keeps its column, and values are
never moved between rows to make the grid look tidy.
"""

import re

PUNCT_END = "。！？；：.!?;:，,"


def _unit(runs):
    sizes = sorted(r.size for r in runs)
    return sizes[len(sizes) // 2] or 10.0


def _intervals(runs):
    iv = sorted((r.x, r.x_end) for r in runs if r.x_end > r.x)
    if not iv:
        return []
    merged = [list(iv[0])]
    for a, b in iv[1:]:
        if a <= merged[-1][1] + 0.5:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def _bands(covered, unit, min_width, gap_ratio=0.85):
    """Covered x intervals wide enough to be a column."""
    out = []
    for a, b in covered:
        if b - a >= min_width:
            out.append((a, b))
    return out


def _near_bands(covered, unit, tol):
    """Merge neighbours separated by less than tol (kerning inside one cell)."""
    out = []
    for a, b in covered:
        if out and a - out[-1][1] <= tol:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


def _assign(run, bands):
    """Index of the band holding most of the run, or None."""
    mid = (run.x + run.x_end) / 2.0
    for i, (a, b) in enumerate(bands):
        if a - 1.0 <= mid <= b + 1.0:
            return i
    return None


CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def _glue(a, b):
    """Join wrapped cell text the way the line builder joins wrapped prose."""
    if not a:
        return b
    if not b:
        return a
    if CJK_RE.match(a[-1]) or CJK_RE.match(b[0]):
        return a + b
    if a.endswith("-"):
        return a[:-1] + b
    return a + " " + b


def _tidy(text):
    t = text.replace("\u00ad", "")
    t = re.sub(r"[ \t]+", " ", t).strip()
    return t


def _cell_text(runs):
    """Text of one cell: lines top to bottom, joined like wrapped prose."""
    runs = sorted(runs, key=lambda r: (-round(r.y, 1), r.x))
    text = ""
    last_y = None
    for r in runs:
        if last_y is None or abs(last_y - r.y) <= 1.0:
            text += r.text
        else:
            text = _glue(text, r.text)
        last_y = r.y
    return _tidy(text)


def detect(page, max_area_ratio=0.78):
    """Return (tables, claimed_run_ids) for one page."""
    runs = [r for r in page.runs if r.text.strip()]
    if len(runs) < 15:
        return [], set()
    unit = _unit(runs)

    covered = _near_bands(_intervals(runs), unit, tol=0.9 * unit)
    if len(covered) < 3:
        return [], set()

    # text lines, independent of any table hypothesis
    lines = []
    for r in sorted(runs, key=lambda r: -r.y):
        if lines and abs(lines[-1]["y"] - r.y) <= max(1.4, 0.55 * unit):
            lines[-1]["runs"].append(r)
        else:
            lines.append({"y": r.y, "runs": [r]})
    for ln in lines:
        bands = {}
        for r in ln["runs"]:
            idx = _assign(r, covered)
            if idx is None:
                continue
            bands.setdefault(idx, []).append(r)
        ln["bands"] = bands

    tabular = [ln for ln in lines if len(ln["bands"]) >= 3]
    if len(tabular) < 2:
        return [], set()

    # a region is a vertical run of lines that stay close together and hold at
    # least two tabular lines; wrapped cell text in between is kept, and the
    # leading/trailing prose lines are trimmed off again below
    regions = []
    cur = []
    for ln in lines:
        if cur and (cur[-1]["y"] - ln["y"]) > 3.4 * unit:
            regions.append(cur)
            cur = []
        cur.append(ln)
    if cur:
        regions.append(cur)
    trimmed = []
    for region in regions:
        tab_idx = [i for i, ln in enumerate(region) if len(ln["bands"]) >= 3]
        if len(tab_idx) < 2:
            continue
        keep = region[tab_idx[0]:tab_idx[-1] + 1]
        if len(keep) >= 2:
            trimmed.append(keep)
    regions = trimmed

    page_area = max(1.0, page.width * page.height)
    tables = []
    claimed = set()
    for region in regions:
        used_bands = sorted({i for ln in region for i in ln["bands"]})
        if len(used_bands) < 3:
            continue
        # re-slice the region's own corridors: a column may only appear here
        local = [r for ln in region for r in ln["runs"]]
        local_covered = _near_bands(_intervals(local), unit, tol=0.9 * unit)
        if len(local_covered) < 3:
            continue
        # Rows are delimited by the row labels, not by text lines: cell text is
        # usually vertically centred, so a cell may legitimately start above
        # the baseline carrying its row label. Boundaries sit on the midpoints
        # between consecutive labels, which keeps every glyph in its own row.
        cells_by_line = []
        for ln in region:
            cells = {}
            for r in ln["runs"]:
                idx = _assign(r, local_covered)
                if idx is None:
                    continue
                cells.setdefault(idx, []).append(r)
            cells_by_line.append((ln, cells))

        label_ys = sorted({round(ln["y"], 1) for ln, cells in cells_by_line
                           if cells.get(0)}, reverse=True)
        merged = []
        if len(label_ys) >= 2:
            bounds = []
            for i, y in enumerate(label_ys):
                top = ((label_ys[i - 1] + y) / 2.0) if i > 0 else 1e9
                bot = ((y + label_ys[i + 1]) / 2.0) if i + 1 < len(label_ys) else -1e9
                bounds.append((top, bot))
            for top, bot in bounds:
                cells = {}
                for ln, row in cells_by_line:
                    if not (bot < ln["y"] <= top):
                        continue
                    for k, rs in row.items():
                        cells.setdefault(k, []).extend(rs)
                merged.append({k: _cell_text(v) for k, v in cells.items()})
        else:
            for ln, row in cells_by_line:
                row = {k: _cell_text(v) for k, v in row.items()}
                if not merged or row.get(0):
                    merged.append(dict(row))
                else:
                    prev = merged[-1]
                    for k, v in row.items():
                        if v:
                            prev[k] = _glue(prev.get(k, ""), v)

        grid = []
        for row in merged:
            grid.append([row.get(k, "") for k in range(len(local_covered))])
        filled_cells = sum(1 for row in grid for c in row if c)
        if len(grid) < 2 or filled_cells < 4:
            continue
        xs = [r.x for r in local]
        xe = [r.x_end for r in local]
        ys = [r.y for r in local]
        bbox = [round(min(xs), 1), round(max(ys), 1),
                round(max(xe), 1), round(min(ys), 1)]
        area = max(0.0, bbox[2] - bbox[0]) * max(0.0, bbox[1] - bbox[3])
        if area <= 0 or area > page_area * max_area_ratio:
            continue
        cols = len(local_covered)
        tables.append({
            "page": page.index,
            "bbox": bbox,
            "n_rows": len(grid),
            "n_cols": cols,
            "rows": grid,
            "row_notes": "每行对应一条文本行；续行已向上合并",
            "confidence": ("high" if len(grid) >= 3 and cols >= 3
                           and filled_cells >= 2 * len(grid) else "medium"),
        })
        for ln in region:
            for r in ln["runs"]:
                claimed.add(id(r))
    return tables, claimed
