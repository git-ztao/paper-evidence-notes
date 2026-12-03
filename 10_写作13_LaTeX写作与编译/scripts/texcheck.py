"""Structural checks: what will break the build, and where.

The premise of this module is that a compiler's error message is a symptom,
not a diagnosis. `! Missing $ inserted` on line 118 does not mean line 118 is
wrong -- it means an unescaped `_` or `^` was met in text mode, and TeX only
noticed when it tried to typeset it. So every finding here carries four
things:

    where       file, line, column, and the offending line's text
    what        the symptom a compiler would print
    why         the root cause in the author's terms
    fix         the edit that removes the cause, not the symptom

The check order is also deliberate: state errors (unbalanced braces and
environments, unclosed math) are reported first and, when present, the
downstream noise they generate is suppressed. That is the difference between
"your file has one missing brace on line 40" and forty cascading complaints.

Findings are graded:

    error   the build cannot produce a correct PDF
    warn    the build succeeds, the output is wrong or fragile
    note    worth knowing, cannot be decided without the author
"""

import io
import os
import re

import known

ERROR = "error"
WARN = "warn"
NOTE = "note"

RULE_CMDS = ("hline", "toprule", "midrule", "bottomrule", "addlinespace",
             "specialrule", "endhead", "endfoot", "endlastfoot",
             "endfirsthead", "hdashline", "hline")
RULE_ARG_CMDS = ("cmidrule", "cline", "hhline")

# Packages that must be loaded *before* hyperref; loading hyperref first is
# the classic "I get an error from a package I did not touch" case.
BEFORE_HYPERREF = ("geometry", "longtable", "float", "caption", "subcaption",
                   "array", "tabularx", "amsmath", "amsthm")

KERNEL_CLASSES = ("article", "report", "book", "letter", "scrartcl",
                  "scrreprt", "scrbook", "memoir")


class Report(object):
    def __init__(self, source):
        self.source = source
        self.items = []

    def add(self, code, severity, offset=None, line=None, message="",
            root_cause="", fix="", evidence="", **extra):
        src = self.source
        if line is None and offset is not None:
            line, col = src.pos(offset)
        elif offset is not None:
            _, col = src.pos(offset)
        else:
            col = None
        line = line or 1
        snippet = src.line_text(line).strip()
        if len(snippet) > 90:
            snippet = snippet[:87] + "..."
        item = {
            "code": code,
            "severity": severity,
            "file": src.name,
            "line": line,
            "col": col,
            "snippet": snippet,
            "message": message,
            "root_cause": root_cause,
            "fix": fix,
            "evidence": evidence,
            "_source_abs": src.path,
        }
        item.update(extra)
        self.items.append(item)
        return item


# --------------------------------------------------------------- environments
def env_spans(scan):
    """Matched begin/end pairs as {name, start, stop, begin, end}.

    Unmatched begins are dropped here: the scanner already recorded them as
    UNCLOSED_ENV, and re-reporting them per check would multiply one mistake
    into a dozen findings.
    """
    envs = sorted(scan["envs"], key=lambda e: e["offset"])
    stack, spans = [], []
    for env in envs:
        if env["kind"] == "begin":
            stack.append(env)
            continue
        idx = None
        for k in range(len(stack) - 1, -1, -1):
            if stack[k]["name"] == env["name"]:
                idx = k
                break
        if idx is None:
            continue
        begin = stack[idx]
        del stack[idx:]
        spans.append({"name": env["name"], "start": begin["offset"],
                      "stop": env["offset"], "begin": begin, "end": env})
    spans.sort(key=lambda s: s["start"])
    return spans


def math_regions(scan):
    """Every region typeset in math mode, however it was opened."""
    regions = []
    for span in scan["math"]:
        regions.append({"kind": span["kind"], "start": span["start"],
                        "end": span["end"], "line": span["line"]})
    for span in env_spans(scan):
        if span["name"] in ("equation", "equation*", "align", "align*",
                            "gather", "gather*", "multline", "multline*",
                            "flalign", "flalign*", "eqnarray", "eqnarray*",
                            "displaymath", "math", "alignat", "alignat*"):
            regions.append({"kind": span["name"], "start": span["start"],
                            "end": span["stop"], "line": span["begin"]["line"]})
    regions.sort(key=lambda r: r["start"])
    return regions


# ------------------------------------------------------------------ tabular
def _skip_balanced(spec, i):
    """i points at '{'; return index just past the matching '}'."""
    depth = 0
    n = len(spec)
    while i < n:
        ch = spec[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def colspec_detail(spec):
    """Column spec -> [{"type": "l"|"c"|"p"..., "width": "2cm"|None}]."""
    if spec is None:
        return None
    out = []
    i, n = 0, len(spec)
    while i < n:
        ch = spec[i]
        if ch in "lcrX":
            out.append({"type": ch, "width": None})
            i += 1
        elif ch in "pmb":
            i += 1
            width = None
            if i < n and spec[i] == "{":
                j = _skip_balanced(spec, i)
                width = spec[i + 1:j - 1].strip()
                i = j
            out.append({"type": ch, "width": width})
        elif ch == "*":
            i += 1
            times = 1
            if i < n and spec[i] == "{":
                j = _skip_balanced(spec, i)
                try:
                    times = int(spec[i + 1:j - 1].strip())
                except (ValueError, IndexError):
                    times = 1
                i = j
            inner = []
            if i < n and spec[i] == "{":
                j = _skip_balanced(spec, i)
                inner = colspec_detail(spec[i + 1:j - 1]) or []
                i = j
            out.extend(inner * max(0, times))
        elif ch in "@!><":
            i += 1
            if i < n and spec[i] == "{":
                i = _skip_balanced(spec, i)
        else:
            i += 1
    return out


def colspec_columns(spec):
    """Number of columns a tabular column spec declares."""
    detail = colspec_detail(spec)
    return None if detail is None else len(detail)


# LaTeX length units in points. em/ex follow the 10pt default used by most
# Chinese and English templates; when that assumption matters (it changes the
# answer by ~20%), the check simply does not fire.
LENGTH_UNITS = {"pt": 1.0, "bp": 1.00375, "mm": 2.845276, "cm": 28.45276,
                "in": 72.27, "pc": 12.0, "dd": 1.070, "cc": 12.80,
                "em": 10.0, "ex": 4.30554, "sp": 1.0 / 65536.0}

PAPER_WIDTH = {"a4paper": 597.50787, "letterpaper": 612.0, "a5paper": 420.0,
               "b5paper": 498.0, "legalpaper": 612.0}

CLASS_TEXTWIDTH = {"10pt": 345.0, "11pt": 360.0, "12pt": 390.0}


def parse_length(spec, base=None):
    """Convert a LaTeX length to points, or None if it cannot be resolved."""
    if not spec:
        return None
    spec = spec.strip()
    fraction = re.match(r"^([\d.]+)\s*\\(textwidth|linewidth|columnwidth)$",
                        spec)
    if fraction:
        if base is None:
            return None
        try:
            return float(fraction.group(1)) * base
        except ValueError:
            return None
    match = re.match(r"^([\d.]+)\s*([a-z]{2})$", spec)
    if match and match.group(2) in LENGTH_UNITS:
        try:
            return float(match.group(1)) * LENGTH_UNITS[match.group(2)]
        except ValueError:
            return None
    return None


def textwidth_pt(scan):
    """\\textwidth in points when it can be established, otherwise None.

    Deliberately strict. Guessing \\textwidth would turn a useful width check
    into a source of false warnings on every template with unusual margins, so
    the value is only returned when the source states it outright:
    \\setlength{\\textwidth}{...}, geometry's textwidth=, or geometry's
    margin=/left,right= together with a known paper size.
    """
    text = scan["source"].text
    match = re.search(r"\\setlength\s*\{\s*\\textwidth\s*\}\s*\{([^}]*)\}", text)
    if match:
        value = parse_length(match.group(1))
        if value:
            return value

    docclass = re.search(r"\\documentclass\s*(\[[^\]]*\])?\s*\{([^}]*)\}", text)
    options = (docclass.group(1) or "").strip("[]") if docclass else ""
    size = "10pt"
    paper = "letterpaper"
    for option in [o.strip() for o in options.split(",") if o.strip()]:
        if option in CLASS_TEXTWIDTH:
            size = option
        if option in PAPER_WIDTH:
            paper = option
    paper_pt = PAPER_WIDTH.get(paper, 612.0)

    geo = re.search(r"\\usepackage\s*\[([^\]]*)\]\s*\{geometry\}", text)
    if not geo:
        return None
    opts = {}
    for part in geo.group(1).split(","):
        if "=" in part:
            key, value = part.split("=", 1)
            opts[key.strip()] = value.strip()
    for key in ("a4paper", "letterpaper", "a5paper", "b5paper"):
        if key in opts or key in (geo.group(1) or ""):
            paper_pt = PAPER_WIDTH[key]
    if "textwidth" in opts:
        return parse_length(opts["textwidth"], paper_pt)
    left = parse_length(opts.get("left") or opts.get("lmargin"), paper_pt)
    right = parse_length(opts.get("right") or opts.get("rmargin"), paper_pt)
    if left is not None and right is not None:
        return paper_pt - left - right
    margin = parse_length(opts.get("margin") or opts.get("hmargin"), paper_pt)
    if margin is not None:
        return paper_pt - 2 * margin
    return None


def table_width_problem(scan, span, detail, textwidth):
    """Return (total_pt, textwidth_pt) when a fixed-width table overflows."""
    if textwidth is None or not detail:
        return None
    if not all(col["width"] for col in detail):
        # Mixed or natural-width columns: LaTeX itself decides, nothing to say.
        return None
    widths = [parse_length(col["width"], textwidth) for col in detail]
    if any(w is None for w in widths):
        return None
    text = scan["source"].text
    colsep = 6.0
    match = re.search(r"\\setlength\s*\{\s*\\tabcolsep\s*\}\s*\{([^}]*)\}", text)
    if match:
        colsep = parse_length(match.group(1)) or 6.0
    total = sum(widths) + 2.0 * colsep * len(widths)
    if total > textwidth + 1.0:
        return total, textwidth
    return None


def _is_rule_row(text):
    body = re.sub(r"\\begin\{[^}]*\}(\s*\[[^\]]*\])?(\s*\{[^{}]*\}){0,2}",
                  "", text)
    body = re.sub(r"\\end\{[^}]*\}", "", body)
    for cmd in RULE_ARG_CMDS:
        body = re.sub(r"\\%s\*?(\s*\[[^\]]*\])?\s*\{[^{}]*\}" % cmd, "", body)
    for cmd in RULE_CMDS:
        body = re.sub(r"\\%s\b" % cmd, "", body)
    return not body.strip()


def _rows(scan, span, spans):
    inner = [s for s in spans
             if s["start"] > span["start"] and s["stop"] < span["stop"]]

    def nested(off):
        return any(s["start"] < off < s["stop"] for s in inner)

    breaks = [c["offset"] for c in scan["commands"]
              if c["name"] == "\\\\" and span["start"] < c["offset"] < span["stop"]
              and not nested(c["offset"])]
    amps = [s for s in scan["specials"]
            if s["char"] == "&" and span["start"] < s["offset"] < span["stop"]
            and not nested(s["offset"])]
    multicols = [c for c in scan["commands"]
                 if c["name"] in ("multicolumn", "multirow")
                 and span["start"] < c["offset"] < span["stop"]
                 and not nested(c["offset"])]
    bounds = [span["start"]] + sorted(breaks) + [span["stop"]]
    src = scan["source"]
    rows = []
    for a, b in zip(bounds, bounds[1:]):
        row_amps = [x for x in amps if a <= x["offset"] < b]
        row_mc = [c for c in multicols if a <= c["offset"] < b]
        extra = 0
        for cmd in row_mc:
            if cmd["name"] != "multicolumn":
                continue
            try:
                extra += max(0, int(str(cmd.get("arg", "")).strip()) - 1)
            except ValueError:
                pass
        raw = src.text[a:b]
        # A segment starts with the `\\` that closed the *previous* row. Strip
        # it before deciding anything: otherwise `\bottomrule` after a row
        # break reads as a one-cell row, and every complaint lands one line up.
        skip = 0
        if a != span["start"]:
            lead_cs = re.match(r"\\\\(\*)?(\s*\[[^\]]*\])?", raw)
            if lead_cs:
                skip = lead_cs.end()
        text = raw[skip:]
        lead = len(text) - len(text.lstrip())
        rows.append({"from": a, "to": b, "amps": len(row_amps),
                     "spin": extra, "text": text,
                     "content_from": a + skip + lead})
    return rows


# --------------------------------------------------------------- the checks
def check_scan_state(scan, rep):
    """Problems the state machine itself found, reported in causal order."""
    by_code = {}
    for err in scan["scan_errors"]:
        by_code.setdefault(err["code"], []).append(err)

    for err in by_code.get("UNCLOSED_MATH", []):
        kind = err.get("kind", "$")
        closer = {"$": "$", "$$": "$$", "\\(": "\\)", "\\[": "\\]"}.get(kind, "$")
        rep.add("UNCLOSED_MATH", ERROR, offset=err["offset"],
                message="数学模式 %s 只在第 %d 行打开，直到文件末尾都没有闭合"
                        % (kind, err["line"]),
                root_cause="TeX 从 %s 之后一直按数学模式排版，遇到文本会报 "
                           "Missing $ inserted 或 Missing } inserted"
                           % kind,
                fix="在第 %d 行打开处附近补上 %s；若本意是全球符号，"
                    "把 %s 改成 \\text{} 或转义" % (err["line"], closer, kind),
                evidence="扫描器在文件末尾仍有未关闭的数学区间")

    for err in by_code.get("NESTED_MATH", []):
        rep.add("NESTED_MATH", ERROR, offset=err["offset"],
                message="在已打开的数学模式（第 %d 行 %s）里又开始了 %s"
                        % (scan["source"].pos(err["outer_offset"])[0],
                           err.get("outer_kind"), err.get("inner_kind")),
                root_cause="LaTeX 不支持数学模式嵌套，第二个 $ 被当作关闭符，"
                           "导致后续整段文字的数学/文本模式互换",
                fix="若要排版美元符号用 \\$；若想切回文本用 \\text{}；"
                    "若是漏了 $，补在应有位置",
                evidence="扫描器在数学区间内再次遇到开区间定界符")

    for err in by_code.get("STRAY_MATH_CLOSE", []):
        rep.add("STRAY_MATH_CLOSE", ERROR, offset=err["offset"],
                message="没有对应的开区间，却出现了数学模式关闭符 %s"
                        % err.get("closer"),
                root_cause="多了一个关闭符，或前面的开区间已被注释/转义吃掉",
                fix="删除该关闭符；若前面确有公式，检查开区间是否写成 \\$ 或被 %% 注释",
                evidence="扫描器在文本模式下遇到关闭定界符")

    for err in by_code.get("UNCLOSED_VERBATIM", []):
        rep.add("UNCLOSED_VERBATIM", ERROR, offset=err["offset"],
                message="%s 环境没有对应的 \\end{%s}"
                        % (err.get("env"), err.get("env")),
                root_cause="verbatim 类环境按原样读取，环境内出现的 "
                           "\\end{...} 也算正文，因此必须精确配对",
                fix="补上 \\end{%s}；若环境内本就包含该字符串，改用 "
                    "\\begin{Verbatim}[samepage=false]" % err.get("env"),
                evidence="扫描到文件末尾仍未找到结束标记")

    for err in by_code.get("UNCLOSED_VERB", []):
        rep.add("UNCLOSED_VERB", ERROR, offset=err["offset"],
                message="\\verb 的分隔符没有配对",
                root_cause="\\verb 用后一个字符作分隔符，同一行内必须再现一次",
                fix="补上结束分隔符，或改用 \\texttt{}",
                evidence="同一行内未找到第二个分隔符")

    for err in by_code.get("VERB_BAD_DELIM", []):
        rep.add("VERB_BAD_DELIM", ERROR, offset=err["offset"],
                message="\\verb 后面直接跟了字母，LaTeX 无法确定分隔符",
                root_cause="\\verb 的分隔符不能是字母，因为字母会被并进命令名",
                fix="换成 \\verb|...| 或 \\verb!...! 这类非字母分隔符",
                evidence="\\verb 后首个字符属于 [A-Za-z]")

    for err in by_code.get("UNCLOSED_ENV", []):
        rep.add("UNCLOSED_ENV", ERROR, offset=err["offset"],
                message="\\begin{%s} 没有对应的 \\end{%s}"
                        % (err.get("env"), err.get("env")),
                root_cause="环境未闭合会让后续所有内容都被当作该环境的内容，"
                           "报错通常出现在很远的地方",
                fix="在应有位置补 \\end{%s}" % err.get("env"),
                evidence="环境栈在文件末尾仍有残留", env=err.get("env"))


def check_braces(scan, rep):
    stack = []
    for brace in sorted(scan["braces"], key=lambda b: b["offset"]):
        if brace["kind"] == "open":
            stack.append(brace)
        elif stack:
            stack.pop()
        else:
            rep.add("EXTRA_BRACE", ERROR, offset=brace["offset"],
                    message="多出一个右花括号 }",
                    root_cause="TeX 报 Extra } 或 Too many }'s，随后整段排版错位",
                    fix="删除该 } 或补上对应的 {；常见于 \\newcommand 与公式混写",
                    evidence="括号栈为空时遇到右括号")
    for brace in stack:
        rep.add("UNBALANCED_BRACE", ERROR, offset=brace["offset"],
                message="左花括号 { 未闭合",
                root_cause="TeX 会一路吞到文件末尾，报 "
                           "Runaway argument? 或 File ended while scanning",
                fix="在该 { 之后补 }；若 { 后是多行命令参数，检查是否漏了行尾的 }",
                evidence="文件结束时括号栈深度为 %d" % len(stack))


def check_env_order(scan, rep):
    """\\end{a} closing \\begin{b} -- reported at the \\end, where the typo is."""
    stack = []
    for env in sorted(scan["envs"], key=lambda e: e["offset"]):
        if env["kind"] == "begin":
            stack.append(env)
            continue
        if not stack:
            rep.add("ENV_MISMATCH", ERROR, offset=env["offset"],
                    message="\\end{%s} 没有对应的 \\begin" % env["name"],
                    root_cause="环境栈已空，该 \\end 会被 TeX 报为 "
                               "LaTeX Error: \\begin{...} ended by \\end{%s}"
                               % env["name"],
                    fix="删除该 \\end，或补上缺少的 \\begin",
                    evidence="处理 \\end 时环境栈为空", env=env["name"])
            continue
        if stack[-1]["name"] == env["name"]:
            stack.pop()
            continue
        match = None
        for k in range(len(stack) - 1, -1, -1):
            if stack[k]["name"] == env["name"]:
                match = k
                break
        if match is None:
            rep.add("ENV_MISMATCH", ERROR, offset=env["offset"],
                    message="\\end{%s} 与当前打开的 \\begin{%s}（第 %d 行）不匹配"
                            % (env["name"], stack[-1]["name"],
                               stack[-1]["line"]),
                    root_cause="环境名拼写不一致，或中间某处漏了 \\end",
                    fix="把这里的 %s 改成 %s；若两者都应存在，"
                        "在中间补上 \\end{%s}"
                        % (env["name"], stack[-1]["name"], stack[-1]["name"]),
                    evidence="栈顶为 %s，未在栈中找到 %s"
                             % (stack[-1]["name"], env["name"]),
                    env=env["name"], expected=stack[-1]["name"])
            continue
        for k in range(len(stack) - 1, match, -1):
            rep.add("ENV_MISMATCH", ERROR, offset=stack[k]["offset"],
                    message="\\begin{%s}（第 %d 行）在内层未闭合就被 "
                            "\\end{%s} 截断"
                            % (stack[k]["name"], stack[k]["line"], env["name"]),
                    root_cause="嵌套环境交叉：A 里开了 B，却先关了 A",
                    fix="在 \\end{%s} 之前补 \\end{%s}"
                        % (env["name"], stack[k]["name"]),
                    evidence="栈内顺序与源码关闭顺序相反", env=stack[k]["name"])
        del stack[match:]


def check_math_symbols(scan, rep):
    for special in scan["specials"]:
        if special["math"]:
            continue
        ch = special["char"]
        if ch == "&" and special["align"]:
            continue
        if ch == "&":
            rep.add("MISPLACED_ALIGN", ERROR, offset=special["offset"],
                    message="& 出现在表格/对齐环境之外",
                    root_cause="TeX 报 Misplaced alignment tab character &；"
                               "多因漏写 \\begin{tabular}，或本意是字面 &",
                    fix="转义成 \\&；若本意是分列，确认外层有 tabular/align",
                    evidence="该 & 不在 %s 任一环境内"
                             % "/".join(sorted(texscan_align_envs())))
        elif ch == "_":
            rep.add("UNDERSCORE_IN_TEXT", ERROR, offset=special["offset"],
                    message="文本模式下出现未转义的下划线 _",
                    root_cause="TeX 把 _ 当作数学下标，报 Missing $ inserted；"
                               "真正的错因是此处不在数学模式",
                    fix="改成 \\_（文件名、变量名常见）；若本意是下标，"
                        "用 $x_{1}$ 包起来",
                    evidence="该位置不属于任何 $...$、\\(...\\) 或 equation 环境")
        elif ch == "^":
            rep.add("CARET_IN_TEXT", ERROR, offset=special["offset"],
                    message="文本模式下出现未转义的 ^",
                    root_cause="^ 是数学上标符号，文本模式遇到会报 "
                               "Missing $ inserted",
                    fix="改成 \\^{} 或 \\textasciicircum{}；上标请放进 $...$",
                    evidence="该位置不属于任何数学区间")


def texscan_align_envs():
    import texscan
    return texscan.ALIGN_ENVS


def check_left_right(scan, rep):
    for region in math_regions(scan):
        lefts = [c for c in scan["commands"]
                 if c["name"] == "left"
                 and region["start"] <= c["offset"] < region["end"]]
        rights = [c for c in scan["commands"]
                  if c["name"] == "right"
                  and region["start"] <= c["offset"] < region["end"]]
        if len(lefts) == len(rights):
            continue
        rep.add("LEFT_RIGHT_UNBALANCED", ERROR, offset=region["start"],
                message="数学区间内 \\left 有 %d 个、\\right 有 %d 个"
                        % (len(lefts), len(rights)),
                root_cause="TeX 报 Missing \\right. inserted，"
                           "并把后续内容一直当作该公式的一部分",
                fix="配对补上 \\right 或 \\left；只想单边伸缩时用 \\left. 或 \\right.",
                evidence="区间 %s 起于第 %d 行" % (region["kind"],
                                                  region["line"]))


def check_tabular(scan, rep):
    spans = env_spans(scan)
    textwidth = textwidth_pt(scan)
    for span in spans:
        if span["name"] not in ("tabular", "tabular*", "tabularx",
                                "tabulary", "longtable", "array"):
            continue
        spec = span["begin"].get("colspec")
        detail = colspec_detail(spec)
        expect = None if detail is None else len(detail)
        if expect is None:
            rep.add("TABULAR_NO_COLSPEC", ERROR, offset=span["start"],
                    message="%s 缺少列格式说明" % span["name"],
                    root_cause="TeX 报 Missing # inserted in alignment preamble",
                    fix="补上列格式，如 \\begin{%s}{lcr}" % span["name"],
                    evidence="\\begin{%s} 后未读到 {...} 列格式" % span["name"])
            continue
        if expect <= 0:
            continue
        overflow = table_width_problem(scan, span, detail, textwidth)
        if overflow:
            total, limit = overflow
            rep.add("TABULAR_TOO_WIDE", WARN, offset=span["start"],
                    message="表宽约 %.1fpt，超过版心 %.1fpt"
                            % (total, limit),
                    root_cause="各列固定宽度之和加上列间距超过了 \\textwidth，"
                               "成品里表格会探出页边或在右侧被裁掉",
                    fix="缩小 p{...} 的宽度、减少列数，或按内容改用 tabularx/longtable；"
                        "不要用 \\resizebox 整体缩放来掩盖溢出",
                    evidence="列格式 {%s}，列间距按默认 6pt 计" % spec)
        for row in _rows(scan, span, spans):
            if _is_rule_row(row["text"]):
                continue
            cols = row["amps"] + 1 + row["spin"]
            if cols == expect:
                continue
            src = scan["source"]
            line, _ = src.pos(row.get("content_from", row["from"]))
            rep.add("TABULAR_COL_MISMATCH", ERROR,
                    offset=row.get("content_from", row["from"]),
                    line=line,
                    message="该行列数为 %d，与列格式声明的 %d 列不符"
                            % (cols, expect),
                    root_cause="TeX 报 Extra alignment tab has been changed "
                               "to \\cr，或该行后续列全部错位；"
                               "多一列会挤掉整行，少一列会让后面的行串位",
                    fix="补齐缺少的 & ，或删掉多余的 & ；"
                        "若某格需跨列，用 \\multicolumn{n}{c}{...}",
                    evidence="列格式 {%s} 共 %d 列；本行有 %d 个 &、"
                             "%d 个 multicolumn 增量"
                             % (spec, expect, row["amps"], row["spin"]))


def loaded_packages(scan):
    """Ordered [(package, options, offset, line)] from \\usepackage."""
    out = []
    for cmd in scan["commands"]:
        if cmd["name"] not in ("usepackage", "RequirePackage"):
            continue
        arg = cmd.get("arg")
        if not arg:
            continue
        for name in arg.split(","):
            name = name.strip()
            if name:
                out.append({"name": name, "offset": cmd["offset"],
                            "line": cmd["line"], "options": None})
    return out


def package_options(scan):
    """Options per package, read from the raw text after \\usepackage."""
    text = scan["source"].text
    out = {}
    for cmd in scan["commands"]:
        if cmd["name"] not in ("usepackage", "RequirePackage"):
            continue
        start = cmd["offset"]
        seg = text[start:start + 300]
        opts = ""
        m = re.match(r"\\[A-Za-z]+\*?\s*\[([^\]]*)\]", seg)
        if m:
            opts = m.group(1)
        arg = cmd.get("arg") or ""
        for name in arg.split(","):
            name = name.strip()
            if not name:
                continue
            out.setdefault(name, []).append(
                {"options": opts.strip(), "line": cmd["line"]})
    return out


def check_preamble(scan, rep, required=(), fragment=False):
    if fragment:
        # A file pulled in with \input is not a document: no \documentclass,
        # no \begin{document}, no \title, and its \cite is satisfied by the
        # bibliography in the main file. Every check below would be a false
        # positive on it, so the whole preamble pass is skipped -- the value
        # of checking a fragment is in its structure, not its front matter.
        return
    src = scan["source"]
    cmds = scan["commands"]
    names = [c["name"] for c in cmds]
    text = src.text

    docclass = [c for c in cmds if c["name"] == "documentclass"]
    if not docclass:
        rep.add("MISSING_DOCUMENTCLASS", ERROR, offset=0,
                message="文件里没有 \\documentclass",
                root_cause="TeX 报 Missing \\begin{document} 或直接 "
                           "Undefined control sequence，因为这不是一个完整文档",
                fix="在第一行加 \\documentclass{article}（或模板指定的类）",
                evidence="全文未出现 documentclass 命令")
    begin_doc = [c for c in cmds if c["name"] == "begin"
                 and c.get("arg") == "document"]
    if not begin_doc:
        rep.add("MISSING_BEGIN_DOCUMENT", ERROR, offset=0,
                message="缺少 \\begin{document}",
                root_cause="正文无从开始，TeX 报 Missing \\begin{document}",
                fix="在导言区之后补 \\begin{document}",
                evidence="未找到 begin{document}")
    else:
        body_at = begin_doc[0]["offset"]
        for pkg in loaded_packages(scan):
            if pkg["offset"] > body_at:
                rep.add("PACKAGE_AFTER_BEGIN_DOCUMENT", ERROR,
                        offset=pkg["offset"],
                        message="\\usepackage{%s} 出现在 \\begin{document} 之后"
                                % pkg["name"],
                        root_cause="TeX 报 LaTeX Error: Can be used only in "
                                   "preamble",
                        fix="把该 \\usepackage 移到 \\begin{document} 之前",
                        evidence="第 %d 行已是正文，第 %d 行才加载宏包"
                                 % (begin_doc[0]["line"], pkg["line"]))

    opts = package_options(scan)
    for pkg, entries in sorted(opts.items()):
        distinct = {e["options"] for e in entries}
        if len(entries) > 1 and len(distinct) > 1:
            rep.add("OPTION_CLASH", ERROR, offset=0, line=entries[-1]["line"],
                    message="宏包 %s 被加载了 %d 次且选项不同：%s"
                            % (pkg, len(entries),
                               " / ".join(sorted(x or "(无)" for x in distinct))),
                    root_cause="TeX 报 LaTeX Error: Option clash for package %s；"
                               "第二次加载的选项不会生效，只会中断编译" % pkg,
                    fix="只保留一处 \\usepackage[选项]{%s}，把选项合并" % pkg,
                    evidence="第 %s 行重复加载"
                             % "、".join(str(e["line"]) for e in entries))

    order = [p["name"] for p in loaded_packages(scan)]
    if "hyperref" in order:
        pos = order.index("hyperref")
        before = [p for p in order[:pos] if p in BEFORE_HYPERREF]
        after = [p for p in order[pos + 1:] if p in BEFORE_HYPERREF]
        if after:
            rep.add("HYPERREF_ORDER", WARN, offset=0,
                    message="hyperref 在 %s 之前加载" % "、".join(sorted(set(after))),
                    root_cause="hyperref 会重定义大量命令；它之后再加载的宏包若也"
                               "重定义同名命令，行为取决于加载顺序，常见症状是"
                               "目录/链接错乱、或报错指向一个与问题无关的文件",
                    fix="把 \\usepackage{hyperref} 移到导言区末尾"
                        "（放到 %s 之后）" % "、".join(sorted(set(after))),
                    evidence="加载顺序：%s ... hyperref ... %s"
                             % ("、".join(before[:4]) or "(无)",
                                "、".join(after[:4])))

    has_title = "title" in names
    has_author = "author" in names
    has_maketitle = "maketitle" in names
    title_cmd = next((c for c in cmds if c["name"] == "title"), None)
    if has_title and not has_maketitle:
        rep.add("TITLE_NOT_PRINTED", ERROR,
                offset=title_cmd["offset"] if title_cmd else 0,
                message="定义了 \\title 但没有调用 \\maketitle",
                root_cause="标题不会出现在成品里，模板必填项形同缺失；"
                           "很多模板会因此在封面页留白",
                fix="在 \\begin{document} 之后补 \\maketitle",
                evidence="全文只有 title 没有 maketitle")
    if has_maketitle and not has_title:
        rep.add("MAKETITLE_WITHOUT_TITLE", ERROR, offset=0,
                message="调用了 \\maketitle 但没有 \\title",
                root_cause="TeX 报 LaTeX Error: No \\title given",
                fix="在导言区补 \\title{...}",
                evidence="全文只有 maketitle 没有 title")

    for field in required:
        field = field.strip()
        if not field:
            continue
        if not _has_field(scan, field):
            rep.add("REQUIRED_FIELD_MISSING", ERROR, offset=0,
                    message="模板必填项缺失：%s" % field,
                    root_cause="模板要求该字段，缺失时成品会少一节，"
                               "或模板的检查命令直接报错",
                    fix="补上 %s" % _field_hint(field),
                    evidence="按 --require 指定的必填项逐项检查")

    has_bib = ("bibliography" in names or "printbibliography" in names
               or "begin" in names and _has_env(scan, "thebibliography"))
    cites = [c for c in cmds if c["name"] in
             ("cite", "citep", "citet", "parencite", "textcite", "autocite")]
    if cites and not has_bib:
        rep.add("CITE_WITHOUT_BIBLIOGRAPHY", ERROR, offset=cites[0]["offset"],
                message="有 %d 处 \\cite，但没有任何参考文献列表命令" % len(cites),
                root_cause="TeX 编译后所有引用显示为 [?]，并报 "
                           "There were undefined references",
                fix="补 \\bibliography{refs} + \\bibliographystyle{plain}，"
                    "或 \\printbibliography",
                evidence="首次引用在第 %d 行" % cites[0]["line"])
    if has_bib and not cites:
        rep.add("BIBLIOGRAPHY_WITHOUT_CITE", WARN, offset=0,
                message="有参考文献命令但正文没有 \\cite",
                root_cause="文献表为空或只列出 uncited 条目（取决于样式），"
                           "常见于把文献表当附录贴上去",
                fix="确认是否需要 \\nocite{*}；否则删掉空的文献表命令",
                evidence="全文无 cite 类命令")


def _has_env(scan, name):
    return any(e["kind"] == "begin" and e["name"] == name
               for e in scan["envs"])


def _has_field(scan, field):
    text = scan["source"].text
    if field in ("abstract",):
        return _has_env(scan, "abstract")
    if field in ("keywords", "keyword"):
        # The requirement is "the field is present", not "it was produced by a
        # particular command": \keywords{}, \begin{keywords}, and a plain
        # "\textbf{Keywords:} ..." line are all in real use.
        if re.search(r"\\(keywords?|begin\{keywords\})", text):
            return True
        return bool(re.search(r"(?im)^[^\n]{0,40}(keywords?|关键词)\s*[:：]",
                              text))
    return any(c["name"] == field for c in scan["commands"])


def _field_hint(field):
    hints = {
        "abstract": "\\begin{abstract}...\\end{abstract}",
        "keywords": "\\keywords{...} 或 \\begin{keywords}",
        "title": "\\title{...}",
        "author": "\\author{...}",
        "maketitle": "\\maketitle",
    }
    return hints.get(field, "\\%s{...}" % field)


def check_commands(scan, rep, packages):
    """Undefined control sequences, graded so the false-alarm rate stays low."""
    text = scan["source"].text
    defined = set()
    for cmd in scan["commands"]:
        if cmd["name"] in ("newcommand", "renewcommand", "providecommand",
                           "DeclareMathOperator", "DeclareRobustCommand"):
            arg = (cmd.get("arg") or "").strip().lstrip("\\").strip()
            if arg:
                defined.add(arg)
    for match in re.finditer(r"\\newcommand\*?\s*\{?\s*\\([A-Za-z@]+)", text):
        defined.add(match.group(1))
    for match in re.finditer(r"\\(?:e|g|x)?def\s*\\([A-Za-z@]+)", text):
        defined.add(match.group(1))
    for match in re.finditer(r"\\DeclareMathOperator\*?\s*\{?\s*"
                             r"\\([A-Za-z@]+)", text):
        defined.add(match.group(1))

    seen = set()
    loaded = {p["name"] for p in packages}
    # One finding per missing package, not per command: three \booktabs rules
    # are one mistake ("you forgot \usepackage{booktabs}"), and reporting them
    # three times buries that.
    missing_pkg = {}
    for cmd in scan["commands"]:
        name = cmd["name"]
        if name in ("\\\\",):
            continue
        if name in defined:
            continue
        pkg = known.strict_package_for(name)
        if pkg and pkg not in loaded:
            missing_pkg.setdefault(pkg, []).append((name, cmd))
            continue
        if name in known.KNOWN:
            continue
        if name in seen:
            continue
        seen.add(name)
        # Unknown to the table: decide whether it is a typo or a local macro.
        candidates = known.near_misses(name)
        if candidates:
            rep.add("UNDEFINED_COMMAND", ERROR, offset=cmd["offset"],
                    message="命令 \\%s 不在标准命令表里，疑似拼写错误"
                            % name,
                    root_cause="TeX 报 Undefined control sequence；"
                               "该名字与已知命令仅差一个字符",
                    fix="改成 %s；若确实是自定义命令，确认它在导言区已定义"
                        % " 或 ".join("\\" + c for c in candidates),
                    evidence="编辑距离为 1 的候选：%s" % candidates)
        elif known.package_for(name):
            pkg = known.package_for(name)
            rep.add("UNKNOWN_COMMAND", NOTE, offset=cmd["offset"],
                    message="命令 \\%s 可能是 %s 提供的，但未加载该宏包"
                            % (name, pkg),
                    root_cause="若该命令确实来自 %s，编译会报 "
                               "Undefined control sequence" % pkg,
                    fix="若需要，加载 \\usepackage{%s}；否则忽略本条" % pkg,
                    evidence="命令名出现在 %s 的常见命令表中" % pkg)
        else:
            rep.add("UNKNOWN_COMMAND", NOTE, offset=cmd["offset"],
                    message="命令 \\%s 不在标准命令表中" % name,
                    root_cause="可能来自自定义 .sty 或模板类，也可能是拼错",
                    fix="若编译报 Undefined control sequence，先检查拼写与宏包",
                    evidence="标准命令表与已定义命令中均未找到")

    for pkg, uses in sorted(missing_pkg.items()):
        first = uses[0][1]
        names = []
        for name, _cmd in uses:
            if name not in names:
                names.append(name)
        rep.add("MISSING_PACKAGE", ERROR, offset=first["offset"],
                message="%d 个命令（%s）属于宏包 %s，导言区没有加载它"
                        % (len(uses), "、".join("\\" + n for n in names[:4]),
                           pkg),
                root_cause="TeX 报 Undefined control sequence；"
                           "缺的是 \\usepackage{%s}，不是命令拼写" % pkg,
                fix="在 \\begin{document} 之前加 \\usepackage{%s}" % pkg,
                evidence="首次出现在第 %d 行；涉及行号 %s"
                         % (first["line"],
                            "、".join(str(c["line"]) for _n, c in uses[:8])),
                package=pkg)


def check_text_in_math(scan, rep):
    for cmd in scan["commands"]:
        if cmd["name"] != "text":
            continue
        if cmd["math"]:
            continue
        rep.add("TEXT_CMD_OUTSIDE_MATH", ERROR, offset=cmd["offset"],
                message="\\text{} 用在了文本模式",
                root_cause="amsmath 的 \\text 只在数学模式内有效，"
                           "文本模式会报 Misplaced \\text",
                fix="文本模式直接用普通文字；若想强调用 \\emph{} 或 \\textbf{}",
                evidence="该命令所在位置不在任何数学区间内")


def run(scan, required=(), fragment=False, packages=None):
    """Run every structural check; return (findings, stats).

    `fragment=True` marks a file that is \\input into a document: its front
    matter is skipped, since the parent owns it.

    `packages` lets the caller supply the *document's* package list when
    checking a fragment -- a chapter using \\toprule is fine as long as the
    main file loads booktabs, and checking the chapter in isolation would say
    otherwise.
    """
    rep = Report(scan["source"])
    own = loaded_packages(scan)
    effective = own if packages is None else list(packages)
    check_scan_state(scan, rep)
    check_braces(scan, rep)
    check_env_order(scan, rep)
    check_math_symbols(scan, rep)
    check_left_right(scan, rep)
    check_tabular(scan, rep)
    check_preamble(scan, rep, required, fragment=fragment)
    check_commands(scan, rep, effective)
    check_text_in_math(scan, rep)

    order = {ERROR: 0, WARN: 1, NOTE: 2}
    rep.items.sort(key=lambda f: (order.get(f["severity"], 3), f["line"],
                                  f["code"]))
    stats = {
        "braces": len(scan["braces"]),
        "environments": len(scan["envs"]),
        "math_regions": len(math_regions(scan)),
        "commands": len(scan["commands"]),
        "packages": len(effective),
        "comments": len(scan["comments"]),
        "verbatim": len(scan["verbatim"]),
        "errors": sum(1 for f in rep.items if f["severity"] == ERROR),
        "warns": sum(1 for f in rep.items if f["severity"] == WARN),
        "notes": sum(1 for f in rep.items if f["severity"] == NOTE),
    }
    return rep.items, stats


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import texscan
    if len(sys.argv) < 2:
        sys.stdout.write("usage: texcheck.py FILE.tex\n")
        raise SystemExit(2)
    path = sys.argv[1]
    result = texscan.scan_file(path)
    findings, stats = run(result)
    sys.stdout.write("stats: %s\n" % stats)
    for f in findings:
        sys.stdout.write("[%s] %s %s:%d:%s  %s\n"
                         % (f["severity"][:4], f["code"], f["file"],
                            f["line"], f["col"], f["message"]))
        sys.stdout.write("        why: %s\n" % f["root_cause"])
        sys.stdout.write("        fix: %s\n" % f["fix"])
