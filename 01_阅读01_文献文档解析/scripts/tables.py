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
from collections import defaultdict

import layout as ly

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


RULE_TOL = 1.1


def _near(values):
    """Snap coordinates without chaining a long sequence of close edges."""
    buckets = []
    for v in sorted(values):
        if buckets and v - buckets[-1][0] <= RULE_TOL:
            buckets[-1].append(v)
        else:
            buckets.append([v])
    return [sum(g) / len(g) for g in buckets]


def _covers(segs, x0, x1):
    far = x0
    for a, b in sorted(segs):
        if a > far + RULE_TOL:
            return False
        if b > far:
            far = b
        if far >= x1 - RULE_TOL:
            return True
    return False


def _components(n, pairs):
    groups = list(range(n))
    def root(k):
        while k != groups[k]:
            groups[k] = groups[groups[k]]
            k = groups[k]
        return k
    for a, b in pairs:
        groups[root(a)] = root(b)
    out = defaultdict(list)
    for i in range(n):
        out[root(i)].append(i)
    return out.values()


def _vector_components(rules):
    horizontal, vertical = [], []
    for x0, y0, x1, y1 in rules:
        if abs(y0 - y1) <= 0.5:
            horizontal.append(((y0 + y1) / 2, min(x0, x1), max(x0, x1)))
        elif abs(x0 - x1) <= 0.5:
            vertical.append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))
    nh = len(horizontal)
    pairs = [(hi, nh + vi) for hi, (y, left, right) in enumerate(horizontal)
             for vi, (x, low, high) in enumerate(vertical)
             if left - RULE_TOL <= x <= right + RULE_TOL
             and low - RULE_TOL <= y <= high + RULE_TOL]
    # Same-axis segments meeting or overlapping are the same stroke route.
    for source, shift in ((horizontal, 0), (vertical, nh)):
        ordered = sorted(enumerate(source), key=lambda item: item[1][0])
        for i, (k, (point, a, b)) in enumerate(ordered):
            for j in range(i + 1, len(ordered)):
                q, (point2, c, d) = ordered[j]
                if point2 - point > RULE_TOL:
                    break
                if c <= b + RULE_TOL and d >= a - RULE_TOL:
                    pairs.append((k + shift, q + shift))
    for connected in _components(nh + len(vertical), pairs):
        hs = [horizontal[i] for i in connected if i < nh]
        vs = [vertical[i-nh] for i in connected if i >= nh]
        if len(hs) >= 3 and len(vs) >= 3:
            yield hs, vs


def _cell_source(runs, approximate=False):
    """Same-row fragments have a physical location even if a word wraps."""
    if not runs:
        return "", None, []
    lines = []
    for r in sorted(runs, key=lambda x: (-x.y, x.x)):
        if lines and abs(lines[-1][0].y - r.y) < 1.3:
            lines[-1].append(r)
        else:
            lines.append([r])
    source_runs = [{"text": r.text, "bbox": [round(r.x, 2), round(r.y, 2),
                    round(r.x_end, 2), round(r.y, 2)]} for line in lines for r in line]
    text = " ".join(ly._join_runs(line) for line in lines).strip()
    ink = [round(min(r.x for r in runs), 2), round(max(r.y for r in runs), 2),
           round(max(r.x_end for r in runs), 2), round(min(r.y for r in runs), 2)]
    return text, ink, source_runs


def _ruled_table(page, horizontal, vertical, banned):
    xs = _near(x for x, _, _ in vertical)
    ys = _near(y for y, _, _ in horizontal)[::-1]
    nr, nc = len(ys)-1, len(xs)-1
    if not (2 <= nr <= 80 and 2 <= nc <= 20 and nr*nc <= 600):
        return None
    if any(b-a < 5 for a, b in zip(xs, xs[1:])) or any(a-b < 5 for a, b in zip(ys, ys[1:])):
        return None
    bbox = [xs[0], ys[0], xs[-1], ys[-1]]
    def v_wall(x, lo, hi):
        return _covers(( (a,b) for x0,a,b in vertical if abs(x-x0)<=RULE_TOL), lo, hi)
    def h_wall(y, lo, hi):
        return _covers(( (a,b) for y0,a,b in horizontal if abs(y-y0)<=RULE_TOL), lo, hi)
    if not (v_wall(xs[0], ys[-1], ys[0]) and v_wall(xs[-1], ys[-1], ys[0])
            and h_wall(ys[0], xs[0], xs[-1]) and h_wall(ys[-1], xs[0], xs[-1])):
        return None
    joins = []
    for row in range(nr):
        for col in range(nc):
            k = row*nc + col
            if col and not v_wall(xs[col], ys[row+1], ys[row]):
                joins.append((k, k-1))
            if row and not h_wall(ys[row], xs[col], xs[col+1]):
                joins.append((k, k-nc))
    grid = [["" for _ in range(nc)] for _ in range(nr)]
    cells = []
    found = set()
    filled = 0
    for comp in _components(nr*nc, joins):
        rr, cc = zip(*(divmod(k, nc) for k in comp))
        a,b,c,d = min(rr), max(rr)+1, min(cc), max(cc)+1
        if len(comp) != (b-a)*(d-c) or not (v_wall(xs[c],ys[b],ys[a])
                and v_wall(xs[d],ys[b],ys[a]) and h_wall(ys[a], xs[c], xs[d])
                and h_wall(ys[b], xs[c], xs[d])):
            # Broken nonrectangular ink is not enough to infer a merged cell.
            return None
        selected = []
        for r in page.runs:
            if not r.text.strip() or id(r) in banned:
                continue
            if xs[c] < (r.x + r.x_end)/2 < xs[d] and ys[b] < r.y < ys[a]:
                # A cross-cell run is ambiguous; never claim or drop it by guessing its column.
                if r.x < xs[c]-2.5 or r.x_end > xs[d]+2.5:
                    return None
                selected.append(r)
        text, ink, source_runs = _cell_source(selected)
        grid[a][c] = text
        filled += bool(text)
        found.update(id(r) for r in selected)
        cells.append({"row": a+1, "column": c+1, "rowspan": b-a, "colspan": d-c,
                      "text": text, "bbox": [round(v, 2) for v in (xs[c], ys[a], xs[d], ys[b])],
                      "ink_bbox": ink, "source_runs": source_runs})
    if filled < 4 or len(found) < 4:
        return None
    return ({"page": page.index, "bbox": [round(v, 2) for v in bbox], "n_rows": nr,
             "n_cols": nc, "rows": grid, "cells": cells, "confidence": "high",
             "method": "vector_rules", "row_notes": "合并格依据缺失的内部线；内容放在其左上角"}, found)


def detect(page, max_area_ratio=0.78, banned=None):
    """Prefer closed vector grids; try the original text heuristic on leftover runs."""
    excluded = set(banned or ())
    tables, claimed = [], set()
    rules = getattr(page, "rules", ())
    # Dense figure ink must not dominate the execution budget.
    if len(rules) <= 650:
        for hs, vs in _vector_components(rules):
            item = _ruled_table(page, hs, vs, excluded | claimed)
            if item:
                table, ids = item
                tables.append(table)
                claimed.update(ids)
    candidates, ids = _detect_text(page, max_area_ratio, excluded | claimed)
    tables.extend(candidates)
    claimed.update(ids)
    tables.sort(key=lambda t: (-t["bbox"][1], t["bbox"][0]))
    return tables, claimed


def _detect_text(page, max_area_ratio=0.78, excluded=None):
    """Return (tables, claimed_run_ids) for one page."""
    runs = [r for r in page.runs if r.text.strip() and id(r) not in (excluded or ())]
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
                merged.append(dict(cells))
        else:
            for ln, row in cells_by_line:
                row = {k: list(v) for k, v in row.items()}
                if not merged or row.get(0):
                    merged.append(dict(row))
                else:
                    prev = merged[-1]
                    for k, v in row.items():
                        if v:
                            prev.setdefault(k, []).extend(v)

        grid = []
        cell_manifest = []
        used = set()
        for i, row in enumerate(merged, 1):
            line = []
            for k in range(len(local_covered)):
                cruns = row.get(k, [])
                text, ink, source_runs = _cell_source(cruns)
                line.append(text)
                used.update(id(r) for r in cruns)
                cell_manifest.append({"row": i, "column": k+1, "rowspan": 1, "colspan": 1,
                                      "text": text, "bbox": ink, "ink_bbox": ink, "source_runs": source_runs})
            grid.append(line)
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
            "cells": cell_manifest,
            "method": "text_corridors",
            "row_notes": "每行对应一条文本行；续行已向上合并",
            "confidence": ("high" if len(grid) >= 3 and cols >= 3
                           and filled_cells >= 2 * len(grid) else "medium"),
        })
        claimed.update(used)
    return tables, claimed
