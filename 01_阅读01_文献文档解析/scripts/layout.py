"""Layout layer: glyph runs -> lines -> reading order -> paragraphs -> blocks.

The reader hands back positioned runs in device space (origin bottom-left, y up).
Everything a reader actually sees is decided here:

  * runs sharing a baseline form a line; gaps inside a line become spaces only
    when they are wide enough to be a real word gap (CJK advances are ~0);
  * a vertical gutter that no line crosses means two columns, so reading order
    is left column then right column, with full-width lines as band separators;
  * text repeated in the top/bottom margin of many pages is a running head or
    a page number, not content;
  * a paragraph continues while the previous line reaches the column's right
    edge and the next line is not indented;
  * block role (title / heading / caption / formula / reference) comes from
    size, numbering pattern and position, never from a single keyword.

Every line keeps its page and geometry so downstream code can quote evidence.
"""

import re

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff]")
SENT_END = "。！？!?；;"
HEADING_NUM = re.compile(r"^\s*(?:\d+(?:\.\d+){0,4}|[一二三四五六七八九十百]+[、.]|"
                         r"[IVXLC]+[.)]|第[一二三四五六七八九十百\d]+[章节部分])\s*")
CAPTION_RE = re.compile(r"^\s*(?:图|表|附图|附表|Figure|Fig\.?|Table|Tab\.?|"
                        r"算法|Algorithm|Listing)\s*[\dA-Z一二三四五六七八九十]+")
REF_ITEM = re.compile(r"^\s*(?:\[\d{1,3}\]|\d{1,3}[.)]\s)")
MATH_HINT = re.compile(r"[=≈≤≥∑∏∫√±×÷∂∆∇∞∈∉⊂⊆∪∩→←↔]")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
PAGE_NO_RE = re.compile(r"^[\s\-–—_·]*(?:第\s*)?(?:\d{1,4}|[ivxlcdmIVXLCDM]{1,6})"
                        r"(?:\s*页)?(?:\s*/\s*\d{1,4})?[\s\-–—_·]*$")


class Line(object):
    __slots__ = ("page", "y", "x0", "x1", "size", "text", "col", "role", "idx",
                 "runs")

    def __init__(self, page, y, x0, x1, size, text, runs=None):
        self.page, self.y, self.x0, self.x1 = page, y, x0, x1
        self.size, self.text = size, text
        self.col = 0
        self.role = "body"
        self.idx = 0
        self.runs = runs or []

    @property
    def width(self):
        return max(0.0, self.x1 - self.x0)

    def bbox(self, page_height):
        """Ink box in top-left origin points: (x0, top, x1, bottom)."""
        top = page_height - self.y - self.size * 0.82
        return (round(self.x0, 1), round(top, 1),
                round(self.x1, 1), round(top + self.size * 1.18, 1))

    def __repr__(self):
        return "Line(p%d y=%.1f %r)" % (self.page, self.y, self.text[:40])


# ---------------------------------------------------------------- lines

_LIG = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
        "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st", "\u2010": "-",
        "\u2011": "-", "\u2013": "-", "\u2014": "-", "\u2018": "'",
        "\u2019": "'", "\u201c": '"', "\u201d": '"'}


def _LIGATURES(text):
    """Normalise typographic ligatures and smart quotes.

    "ﬁne-tuning" must match "fine-tuning" when a quote is searched for, and
    en/em dashes must not survive as different codepoints than a hyphen.
    """
    return "".join(_LIG.get(ch, ch) for ch in text)


def _cjkish(ch):
    """CJK ideographs plus full-width punctuation: typeset without word gaps."""
    if not ch:
        return False
    return bool(CJK_RE.match(ch)) or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef"


def _join_runs(runs, tight=None):
    """Concatenate a baseline's runs, inserting spaces only for real gaps.

    Justified CJK lines carry inter-character glue of up to ~0.2em, so a gap
    alone is not evidence of a word break; when either side is CJK the bar is
    raised. Latin word gaps (~0.25-0.3em) still become a single space.
    """
    runs = sorted(runs, key=lambda r: r.x)
    out = []
    prev = None
    for r in runs:
        text = r.text
        if not text:
            continue
        if prev is not None and tight and (id(r) in tight or id(prev) in tight):
            out.append(text)
            prev = r
            continue
        if prev is not None:
            gap = r.x - prev.x_end
            em = max(1.0, (prev.size + r.size) / 2.0)
            tail = prev.text[-1] if prev.text else ""
            head = text[0] if text else ""
            cjk_gap = _cjkish(tail) or _cjkish(head)
            if gap > 2.2 * em:
                out.append("   ")
            elif gap > (0.70 if cjk_gap else 0.16) * em:
                if not (out and out[-1].endswith(" ")):
                    out.append(" ")
        out.append(text)
        prev = r
    text = "".join(out)
    text = _LIGATURES(text)
    text = text.replace("\u00ad", "")
    text = re.sub(r"[ \t]{2,}", "  ", text)
    return text.strip()


def build_lines(page, y_tol=0.35, skip_ids=None):
    """Cluster a page's runs into lines. y_tol is a fraction of font size.

    skip_ids holds id() of runs already claimed by a table region, so cell
    fragments never leak into running text.
    """
    if not page.runs:
        return []
    runs = [r for r in page.runs if r.text.strip() or len(r.text) > 0]
    if skip_ids:
        runs = [r for r in runs if id(r) not in skip_ids]
    if not runs:
        return []
    runs.sort(key=lambda r: (-r.y, r.x))
    groups = []
    for r in runs:
        placed = False
        for g in reversed(groups[-4:] if len(groups) > 4 else groups):
            tol = max(1.2, y_tol * max(g[0].size, r.size))
            if abs(g[0].y - r.y) <= tol:
                g.append(r)
                placed = True
                break
        if not placed:
            groups.append([r])
    lines = []
    for g in groups:
        for seg in _split_wide(g):
            text = _join_runs(seg)
            if not text:
                continue
            size = max(x.size for x in seg)
            lines.append(Line(page.index, seg[0].y, min(x.x for x in seg),
                              max(x.x_end for x in seg), size, text,
                              sorted(seg, key=lambda r: r.x)))
    lines.sort(key=lambda l: -l.y)
    return _attach_superscripts(lines)


def _attach_superscripts(lines):
    """Glue superscript markers back onto the line they belong to.

    Citation markers and exponents are set smaller and raised a few points, so
    their baseline falls between two body lines and they arrive as their own
    line. Left alone they become standalone paragraphs and cut the sentence
    they annotate; here they are merged back into the nearest body line at
    their own x position.
    """
    if len(lines) < 2:
        return lines
    weights = {}
    for l in lines:
        weights[round(l.size, 1)] = weights.get(round(l.size, 1), 0) + len(l.text)
    base = max(weights.items(), key=lambda kv: kv[1])[0]
    small = [l for l in lines if l.size <= base * 0.8 and len(l.text) <= 12]
    if not small:
        return lines
    big = [l for l in lines if l not in small]
    if not big:
        return lines
    dropped = set()
    for s_line in small:
        best = None
        for t in big:
            if id(t) in dropped:
                continue
            if abs(t.y - s_line.y) > 1.05 * max(t.size, s_line.size):
                continue
            if not (t.x0 - 3.0 <= s_line.x0 <= t.x1 + 3.0 * t.size):
                continue
            dist = abs(t.y - s_line.y)
            if best is None or dist < best[0]:
                best = (dist, t)
        if best is None:
            continue
        target = best[1]
        target.runs = sorted(target.runs + s_line.runs, key=lambda r: r.x)
        # a superscript hugs the word it annotates: no space is inserted where
        # either side of the join is the marker
        target.text = _join_runs(target.runs,
                                 tight={id(r) for r in s_line.runs})
        target.x1 = max(target.x1, s_line.x1)
        dropped.add(id(s_line))
    return [l for l in lines if id(l) not in dropped]


def _split_wide(runs, ratio=2.6):
    """Split one baseline at gaps too wide to be a word space.

    Columns of a two-column paper very often share a baseline, so grouping by
    baseline alone would splice "…delta." with "RIGHT1-1…" on every line. A gap
    wider than a couple of ems is a column or tab boundary, not a space.
    """
    runs = sorted(runs, key=lambda r: r.x)
    segs = [[runs[0]]]
    for prev, run in zip(runs, runs[1:]):
        em = max(1.0, (prev.size + run.size) / 2.0)
        if run.x - prev.x_end > ratio * em:
            segs.append([run])
        else:
            segs[-1].append(run)
    return segs


# ------------------------------------------------------- running heads

def _norm_key(text):
    t = re.sub(r"\d+", "#", text.strip().lower())
    return re.sub(r"\s+", " ", t)


def strip_margins(pages_lines, page_heights, min_pages=4):
    """Return (kept_lines, removed) after dropping running heads and folios.

    A margin line is dropped when the same normalised text (or a bare number)
    sits in the top or bottom margin of at least 40% of the pages. Both the
    zone and the repetition count must agree, so a one-off section heading at
    the top of a page survives.
    """
    removed = []
    if len(pages_lines) < min_pages:
        # too few pages to prove repetition, but a bare folio in the margin is
        # unambiguous on its own and must not leak into the body
        kept = []
        for idx, lines in enumerate(pages_lines):
            h = page_heights[idx] or 1.0
            keep = []
            for line in lines:
                top = h - line.y
                in_zone = top < h * 0.09 or top > h * 0.91
                if in_zone and PAGE_NO_RE.match(line.text) and line.text.strip():
                    removed.append({"page": line.page, "text": line.text,
                                    "zone": "top" if top < h * 0.09 else "bottom"})
                    continue
                keep.append(line)
            kept.append(keep)
        return kept, removed
    zone = 0.09
    counts = {}
    for idx, lines in enumerate(pages_lines):
        h = page_heights[idx]
        seen = set()
        for line in lines:
            top = h - line.y
            in_zone = top < h * zone or top > h * (1 - zone)
            if not in_zone:
                continue
            key = _norm_key(line.text)
            if key and key not in seen:
                seen.add(key)
                counts[key] = counts.get(key, 0) + 1
    threshold = max(2, int(len(pages_lines) * 0.4))
    repeated = {k for k, c in counts.items() if c >= threshold}
    kept = []
    for idx, lines in enumerate(pages_lines):
        h = page_heights[idx]
        keep = []
        for line in lines:
            top = h - line.y
            in_zone = top < h * zone or top > h * (1 - zone)
            key = _norm_key(line.text)
            if in_zone and (key in repeated or PAGE_NO_RE.match(line.text)):
                removed.append({"page": line.page, "text": line.text,
                                "zone": "top" if top < h * zone else "bottom"})
                continue
            keep.append(line)
        kept.append(keep)
    return kept, removed


# ----------------------------------------------------------- columns

def find_gutter(lines, page_width):
    """Locate a two-column gutter: a vertical band no line crosses.

    Returns (left_edge, right_edge) in points, or None. Requires each side to
    hold a decent share of lines and the band to be comfortably wide, which
    keeps single-column pages with a wide indent from being split.
    """
    body = [l for l in lines if l.width > 0]
    if len(body) < 8:
        return None
    lo = min(l.x0 for l in body)
    hi = max(l.x1 for l in body)
    span = hi - lo
    if span < page_width * 0.4:
        return None
    step = 2.0
    buckets = int(span / step) + 1
    cover = [0] * (buckets + 1)
    for l in body:
        a = int((l.x0 - lo) / step)
        b = int((l.x1 - lo) / step)
        for i in range(max(0, a), min(buckets, b) + 1):
            cover[i] += 1

    best = None
    # a gutter lives in the middle 45% of the text span
    i = int(buckets * 0.30)
    limit = int(buckets * 0.72)
    # A genuine gutter may be crossed by an occasional spanning heading.
    cover_limit = max(0, int(len(body) * 0.20))
    while i < limit:
        if cover[i] <= cover_limit:
            floor = cover[i]
            j = i
            while j < limit and cover[j] == floor:
                j += 1
            a, b = lo + i * step, lo + j * step
            if b - a >= max(6.0, page_width * 0.012):
                left = [l for l in body if l.x1 <= b - 1]
                right = [l for l in body if l.x0 >= a + 1]
                crossing = [l for l in body if l.x0 < a and l.x1 > b]
                # Baselines on both sides must overlap vertically. Otherwise
                # a sequence of indented / short prose is not a column split.
                overlap = (min(max(l.y for l in left), max(l.y for l in right))
                           - max(min(l.y for l in left), min(l.y for l in right))
                           if left and right else -1.0)
                if (len(left) >= 3 and len(right) >= 3 and overlap >= 5
                        and len(left) + len(right) >= 0.6 * len(body)
                        and len(crossing) <= len(body) * 0.45):
                    score = (len(left) + len(right), -floor, b-a)
                    if best is None or score > best[0]:
                        best = (score, a, b)
            i = j
        else:
            i += 1
    if best is None:
        return None
    return best[1], best[2]


def order_lines(lines, page_width):
    """Reading order: column by column, full-width lines separate bands."""
    for l in lines:
        l.col = 0
    gutter = find_gutter(lines, page_width)
    if gutter is None:
        lines.sort(key=lambda l: -l.y)
        return lines, None
    a, b = gutter
    ordered = []
    band = []
    bands = []
    by_y = sorted(lines, key=lambda l: -l.y)
    base = body_size(by_y)
    for i, line in enumerate(by_y):
        # A short full-page caption or heading can sit against the left
        # margin. When it is below both preceding columns (not paired at its
        # own y) preserve it as a band boundary as well.
        counterpart = any(other.x0 >= a-1 and abs(other.y-line.y) < 1.4*line.size
                          for other in by_y[max(0, i-4):i+5] if other is not line)
        just_below_right = any(other.x0 >= a-1 and other.y > line.y
                               for other in by_y[max(0, i-6):i])
        short_separator = (line.x1 <= b+1 and not counterpart and just_below_right
                           and (bool(caption_confidence(line.text)) or line.size > 1.20*base))
        if (line.x0 < a - 1 and line.x1 > b + 1) or short_separator:
            bands.append((band, line))
            band = []
        else:
            band.append(line)
    bands.append((band, None))
    for band_lines, _sep in bands:
        left = [l for l in band_lines if l.x1 <= b + 1]
        right = [l for l in band_lines if l.x0 >= a - 1]
        stray = [l for l in band_lines if l not in left and l not in right]
        for l in left:
            l.col = 1
        for l in right:
            l.col = 2
        # a band with content only on one side keeps its own order
        if left and not right:
            ordered.extend(sorted(left, key=lambda l: -l.y))
        elif right and not left:
            ordered.extend(sorted(right, key=lambda l: -l.y))
        else:
            ordered.extend(sorted(left, key=lambda l: -l.y))
            ordered.extend(sorted(right, key=lambda l: -l.y))
        ordered.extend(sorted(stray, key=lambda l: -l.y))
        if _sep is not None:
            ordered.append(_sep)
    return ordered, (a, b)


# -------------------------------------------------------- paragraphs

def _is_cjk(ch):
    return bool(CJK_RE.match(ch or ""))


def _join_wrapped(prev, nxt):
    a = prev.rstrip()
    b = nxt.lstrip()
    if not a:
        return b
    if not b:
        return a
    if a.endswith("-") and len(a) > 1 and a[-2].isalpha() and b[:1].islower():
        return a[:-1] + b
    if _is_cjk(a[-1]) or _is_cjk(b[0]):
        return a + b
    return a + " " + b


def body_size(lines):
    """Dominant font size, weighted by character count."""
    hist = {}
    for l in lines:
        hist[round(l.size, 1)] = hist.get(round(l.size, 1), 0) + len(l.text)
    if not hist:
        return 10.0
    return max(hist.items(), key=lambda kv: kv[1])[0]


def assemble(lines, base, page_width, drop_table=True):
    """Group ordered lines into paragraphs. Returns list of dicts."""
    if not lines:
        return []
    if drop_table:
        lines = [l for l in lines if l.role != "table"]
        if not lines:
            return []
    paras = []
    cur = None
    for line in lines:
        size_ratio = line.size / base if base else 1.0
        big = size_ratio > 1.12
        body_like = size_ratio <= 1.12
        if cur is None:
            cur = _new_para(line)
            paras.append(cur)
            continue
        prev_line = cur["_last"]
        gap = prev_line.y - line.y
        same_col = line.col == cur["col"]
        line_h = max(prev_line.size, line.size) * 1.25
        # geometry of the column, so "reaches the right edge" is measurable
        col_lines = [l for l in lines if l.col == cur["col"]]
        col_right = max([l.x1 for l in col_lines] or [prev_line.x1])
        col_left = min([l.x0 for l in col_lines] or [prev_line.x0])
        reaches_edge = prev_line.x1 >= col_right - max(1.6 * prev_line.size, 3.0)
        indent = line.x0 - col_left
        starts_new = False
        if not same_col:
            starts_new = True
        elif gap > 2.1 * line_h:
            starts_new = True
        elif gap < -0.4 * line_h:
            starts_new = True
        elif big != (prev_line.size / base > 1.12):
            starts_new = True
        elif abs(line.size - prev_line.size) > 0.08 * base:
            # a footnote or a table note set smaller than the body must not be
            # glued onto the paragraph above it
            starts_new = True
        elif indent > 1.2 * line.size and reaches_edge:
            starts_new = True
        elif not reaches_edge and gap > 1.35 * line_h:
            starts_new = True
        elif cur["role_hint"] in ("caption", "reference", "formula") and (
                line.role != cur["role_hint"]):
            starts_new = True
        if starts_new:
            cur = _new_para(line)
            paras.append(cur)
        else:
            cur["text"] = _join_wrapped(cur["text"], line.text)
            cur["_last"] = line
            cur["x1"] = max(cur["x1"], line.x1)
            cur["x0"] = min(cur["x0"], line.x0)
            cur["baselines"].append([round(line.x0, 1), round(line.y, 1), round(line.x1, 1)])
    for p in paras:
        p.pop("_last", None)
    return paras


CAPTION_VERB = re.compile(r"^(的|是|中|所|汇总|显示|列出|给出|表明|说明|可见|展示|"
                          r"对比|记录|对应|报告|汇总了|给出了)")


def caption_confidence(text):
    """'high' for a real caption, 'low' for prose that merely cites a label.

    "表 1 YOLOv8 以来各版本的核心改进" is a caption; "表 1 汇总各版本..." and
    "表 3 的数值由作者重测" are sentences that happen to begin with a label.
    """
    m = CAPTION_RE.match(text)
    if not m:
        return None
    rest = text[m.end():].strip()
    if "。" in text:
        return "low"
    if CAPTION_VERB.match(rest):
        return "low"
    if "，" in text[:m.end() + 12] and len(text) > m.end() + 30:
        return "low"
    return "high"


# --------------------------------------------------------------- tables

def _cells_of_line(line, min_gap=1.2):
    """Split a line into cell spans at gaps wider than one em."""
    runs = line.runs
    if len(runs) < 3:
        return []
    cells = []
    cur = [runs[0]]
    for prev, run in zip(runs, runs[1:]):
        em = max(1.0, (prev.size + run.size) / 2.0)
        if run.x - prev.x_end > min_gap * em:
            cells.append(cur)
            cur = [run]
        else:
            cur.append(run)
    cells.append(cur)
    return [(round(c[0].x, 1), round(c[-1].x_end, 1),
             "".join(r.text for r in c).strip()) for c in cells]


def _new_para(line):
    role = classify_line(line)
    return {"text": line.text, "page": line.page, "x0": line.x0, "x1": line.x1,
            "y": line.y, "size": line.size, "col": line.col,
            "baselines": [[round(line.x0, 1), round(line.y, 1), round(line.x1, 1)]],
            "role_hint": role, "_last": line}


def classify_line(line):
    t = line.text.strip()
    if CAPTION_RE.match(t):
        return "caption"
    if TITLE_LIKE.match(t):
        return "title"
    if REF_ITEM.match(t) and (DOI_RE.search(t) or YEAR_RE.search(t)):
        return "reference"
    if MATH_HINT.search(t) and len(t) < 90:
        frac = len(MATH_HINT.findall(t)) / float(max(1, len(t)))
        if frac > 0.02:
            return "formula"
    return "body"


TITLE_LIKE = re.compile(r"^\s*(?:摘要|Abstract|关键词|关键字|Key\s*words?|"
                        r"参考文献|References|引\s*言|绪\s*论|结\s*论)\s*[:：]?\s*$",
                        re.I)


def role_of(para, base):
    """Final role for a paragraph: heading depth, caption, reference, body.

    A numbered line is only a heading when the number is short and is followed
    by a title-like remainder. "2023 年 1 月，起点为..." starts with digits but
    is prose, and a caption reference inside a sentence ("表 1 汇总了...") is
    prose too -- both are rejected here rather than guessed at.
    """
    t = para["text"].strip()
    if TITLE_LIKE.match(t):
        return "heading", 1
    if para["role_hint"] == "reference":
        return "reference", 0
    if para["role_hint"] == "caption":
        return "caption", 0
    if para["role_hint"] == "formula":
        return "formula", 0
    prose = ("。" in t) or t.endswith(("，", ",", "！", "？")) or len(t) > 110
    # A size increase alone cannot make a complete Latin sentence into a heading.
    prose = prose or bool(re.search(r"[.!?][)\u2019\u201d\"']?$", t) and len(t.split()) >= 5)
    m = re.match(r"^(\d{1,2}(?:\.\d{1,2}){0,3})[、.\s]\s*(\S.{0,88})$", t)
    if m and not prose:
        rest = m.group(2)
        if not rest[:1].isdigit() and "，" not in rest[:30]:
            return "heading", m.group(1).count(".") + 1
    if re.match(r"^[一二三四五六七八九十百]{1,3}[、.]\s*\S", t) and not prose:
        return "heading", 1
    if para["size"] > base * 1.25 and len(t) < 200 and not prose:
        return ("title" if para["page"] == 1 else "heading"), 1
    if para["size"] > base * 1.08 and len(t) < 120 and not prose:
        return "heading", 2
    if para["size"] < base * 0.9 and len(t) > 2:
        # set smaller than the body: footnote, table note or figure note. Named
        # rather than merged, so prose quoting never silently includes it.
        return "footnote", 0
    return "body", 0
