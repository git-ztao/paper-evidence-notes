"""Cross-reference and bibliography resolution, done without a compiler.

The compiler is authoritative about numbering, so this module does not claim
to replace it. It mirrors the counter arithmetic for the constructs that decide
what "Figure 3" will be, and then compares that against what the author wrote.
Two failures are worth the whole module:

  1. `\\ref{fig:arch}` with no matching `\\label` -- compiles fine, prints
     "??", and is only noticed by a reader. The compiler only prints a warning
     buried in a 500-line log.

  2. a hand-typed "图 3" that used to be right. Reorder two floats and LaTeX
     renumbers silently; the prose keeps saying 3. *No* tool in the standard
     toolchain reports this, and it is the single most common way a revised
     manuscript ships a wrong cross-reference.

The second one is why the module simulates counters at all: without a model of
the numbering, "图 7" when only five figures exist is indistinguishable from a
correct reference. With the model, it is a fact.

What is deliberately *not* reported: a number that is in range but points at
the wrong object. That cannot be decided from the source alone, and guessing
would cost more trust than the check earns.
"""

import io
import os
import re

import texcheck

ERROR = texcheck.ERROR
WARN = texcheck.WARN
NOTE = texcheck.NOTE

REF_CMDS = {
    "ref": "any", "pageref": "any", "autoref": "any", "nameref": "any",
    "cref": "any", "Cref": "any", "crefrange": "any", "Crefrange": "any",
    "eqref": "equation",
}
CITE_CMDS = ("cite", "citep", "citet", "citealt", "citealp", "citeauthor",
             "citeyear", "parencite", "textcite", "autocite", "footcite",
             "fullcite", "supercite", "nocite")

CHAPTERED_CLASSES = ("report", "book", "memoir", "scrreprt", "scrbook",
                     "ctexrep", "ctexbook", "elegantbook", "elegantreport",
                     "thuthesis", "ustcthesis", "njuthesis", "sduthesis")

# Math environments that own a number, and how many rows each contributes.
MULTILINE_MATH = ("align", "align*", "gather", "gather*", "eqnarray",
                  "eqnarray*", "multline", "multline*", "flalign", "flalign*",
                  "alignat", "alignat*")
SINGLE_MATH = ("equation", "equation*")
NUMBERED_MATH = MULTILINE_MATH + SINGLE_MATH

BIB_REQUIRED = {
    "article": ("author", "title", "journal", "year"),
    "book": ("title", "publisher", "year"),
    "inbook": ("author", "title", "chapter", "publisher", "year"),
    "incollection": ("author", "title", "booktitle", "publisher", "year"),
    "inproceedings": ("author", "title", "booktitle", "year"),
    "conference": ("author", "title", "booktitle", "year"),
    "phdthesis": ("author", "title", "school", "year"),
    "mastersthesis": ("author", "title", "school", "year"),
    "techreport": ("author", "title", "institution", "year"),
    "misc": (),
    "online": (),
    "unpublished": ("author", "title", "note"),
}

# Hand-typed references. The Chinese forms matter here: a paper written in
# Chinese cites "图 3" and "表 2" far more often than \ref.
HARDCODED = [
    (re.compile(r"(?<![A-Za-z])图\s*(\d+)(?:\s*[-.]\s*(\d+))?"), "figure",
     "图"),
    (re.compile(r"(?<![A-Za-z])表\s*(\d+)(?:\s*[-.]\s*(\d+))?"), "table", "表"),
    (re.compile(r"式\s*[（(]\s*(\d+)\s*[）)]"), "equation", "式"),
    (re.compile(r"\bFig(?:ure)?\.?\s*(\d+)(?:\s*[-.]\s*(\d+))?"), "figure", "Fig."),
    (re.compile(r"\bTab(?:le)?\.?\s*(\d+)(?:\s*[-.]\s*(\d+))?"), "table", "Table"),
    (re.compile(r"\bEq(?:uation)?\.?\s*\((\d+)(?:\s*[-.]\s*(\d+))?\)"), "equation", "Eq."),
]


def _starred(src, cmd, name):
    start = cmd["offset"] + 1 + len(name)
    tail = src.text[start:start + 2]
    return tail.lstrip().startswith("*")


def _alpha(n):
    """1 -> A, 2 -> B ... 27 -> AA (how LaTeX numbers appendices."""
    if n <= 0:
        return "?"
    out = ""
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("A") + rem) + out
    return out


class Counters(object):
    def __init__(self, chaptered=False):
        self.chaptered = chaptered
        self.chapter = 0
        self.section = 0
        self.subsection = 0
        self.subsubsection = 0
        self.figure = 0
        self.table = 0
        self.equation = 0
        self.issued = {"figure": set(), "table": set(), "equation": set()}
        self.appendix = False
        self.float_ctx = []          # stack of {"kind", "number"}

    # -- sectioning -------------------------------------------------------
    def step_section(self):
        self.section += 1
        self.subsection = 0
        self.subsubsection = 0

    def step_subsection(self):
        self.subsection += 1
        self.subsubsection = 0

    def step_subsubsection(self):
        self.subsubsection += 1

    # -- display ---------------------------------------------------------
    def chapter_label(self):
        return _alpha(self.chapter) if self.appendix else "%d" % self.chapter

    def section_label(self):
        if self.chaptered:
            chapter = self.chapter_label()
            if self.section == 0:
                base = chapter if self.chapter else ("A" if self.appendix else "0")
            else:
                base = (chapter + ".%d" % self.section) if self.chapter else "%d" % self.section
        elif self.appendix:
            base = _alpha(self.section)
        else:
            base = "%d" % self.section
        if self.subsection:
            base += ".%d" % self.subsection
        if self.subsubsection:
            base += ".%d" % self.subsubsection
        return base or "0"

    def float_number(self, kind):
        n = self.figure if kind == "figure" else self.table
        if self.chaptered and self.chapter:
            return "%s.%d" % (self.chapter_label(), n)
        return "%d" % n

    def equation_number(self):
        if self.chaptered and self.chapter:
            return "%s.%d" % (self.chapter_label(), self.equation)
        return "%d" % self.equation


def _events(scan):
    events = []
    for env in scan["envs"]:
        events.append((env["offset"], 0, "env", env))
    for cmd in scan["commands"]:
        events.append((cmd["offset"], 1, "cmd", cmd))
    events.sort(key=lambda e: (e[0], e[1]))
    return events


def _math_rows(text, span):
    """Split a math environment body into rows at top-level `\\\\`.

    Each row is a separate numbered equation in align/gather/eqnarray, and
    LaTeX steps the counter per *row*, not per environment. Simulating one
    step per environment would make every `\\ref` after the second row wrong,
    which in turn would make the hand-typed-number check fire on numbers that
    are perfectly correct -- the one kind of failure this module must not have.
    """
    start, stop = span["start"], span["stop"]
    body = text[start:stop]
    rows, depth, i, row_start = [], 0, 0, 0
    while i < len(body):
        ch = body[i]
        if ch == "%":
            nl = body.find("\n", i)
            i = len(body) if nl < 0 else nl
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == "\\" and i + 1 < len(body):
            if body[i + 1] == "\\" and depth == 0:
                rows.append((start + row_start, start + i, body[row_start:i]))
                i += 2
                if i < len(body) and body[i] == "*":
                    i += 1
                row_start = i
                continue
            i += 2
            continue
        i += 1
    rows.append((start + row_start, stop, body[row_start:]))
    return rows


def collect_labels(scan):
    """Label -> {kind, file, line} without simulating numbers.

    Used for files pulled in by \\input/\\include. Numbering there depends on
    counters that live in the main file, so reporting a number would be a
    guess; existence is a fact and is all that cross-file resolution needs.
    """
    out = {}
    stack = []
    for _offset, _prio, kind, item in _events(scan):
        if kind == "env":
            name = item["name"]
            if item["kind"] == "begin":
                stack.append(name)
            elif stack and stack[-1] == name:
                stack.pop()
            elif name in stack:
                while stack and stack[-1] != name:
                    stack.pop()
                if stack:
                    stack.pop()
            continue
        if item["name"] != "label":
            continue
        key = (item.get("arg") or "").strip()
        if not key:
            continue
        target = "section"
        if any(e in stack for e in NUMBERED_MATH):
            target = "equation"
        elif any(e.startswith("figure") for e in stack):
            target = "figure"
        elif any(e.startswith("table") for e in stack):
            target = "table"
        if key not in out:
            out[key] = {"key": key, "kind": target,
                        "file": scan["source"].name, "line": item["line"],
                        "source_path": scan["source"].path}
    return out


def unresolved_refs(scan, known_labels):
    """Refs in this source whose key exists nowhere in the document."""
    out = []
    for cmd in scan["commands"]:
        if cmd["name"] not in REF_CMDS:
            continue
        for key in command_ref_keys(cmd):
            if key not in known_labels:
                out.append({"key": key, "cmd": cmd["name"],
                            "line": cmd["line"], "offset": cmd["offset"]})
    return out


def resolve(scan, bib_files=None, bib_texts=None, main_dir=None,
            extra_labels=None, include_scans=()):
    """Simulate numbering, resolve refs/cites, and report what cannot resolve.

    `extra_labels` carries labels defined in files pulled in with \\input or
    \\include. They are not in this scan's event stream, so their *number*
    cannot be simulated here -- but they do exist, and reporting a \\ref to
    them as undefined would be wrong. They resolve; only their numbering is
    left to the compiler, which is stated in the result.

    When `bib_texts` is not supplied but `main_dir` is, every `*.bib` in that
    directory is read: a reference check with no bibliography loaded cannot
    say anything about citations, and silently reporting nothing is the same
    as not checking.
    """
    extra_labels = extra_labels or {}
    if bib_texts is None and main_dir and os.path.isdir(main_dir):
        bib_texts = {}
        for name in sorted(os.listdir(main_dir)):
            if name.lower().endswith(".bib"):
                path = os.path.join(main_dir, name)
                try:
                    with io.open(path, encoding="utf-8", errors="replace") as fh:
                        bib_texts[path] = fh.read()
                except OSError:
                    continue
    src = scan["source"]
    rep = texcheck.Report(src)
    text = src.text

    classes = [c for c in scan["commands"] if c["name"] == "documentclass"]
    class_name = ""
    for cmd in classes:
        arg = (cmd.get("arg") or "").split(",")[0].strip()
        if arg:
            class_name = arg
            break
    chaptered = class_name in CHAPTERED_CLASSES or any(
        c["name"] == "chapter" for c in scan["commands"])

    counters = Counters(chaptered)
    labels = {}          # key -> record
    label_order = []
    refs = []
    cites = []
    stack = []           # env names currently open
    math_rows = {}       # span start -> {"end": stop, "rows": [(a, b, num)]}
    span_by_start = {}
    for span in texcheck.env_spans(scan):
        if span["name"] in NUMBERED_MATH:
            span_by_start[span["start"]] = span

    for offset, _prio, kind, item in _events(scan):
        if kind == "env":
            name = item["name"]
            if item["kind"] == "begin":
                stack.append(name)
                if name in NUMBERED_MATH:
                    span = span_by_start.get(item["offset"])
                    if span is not None:
                        entries = []
                        for row_start, row_end, body in _math_rows(text, span):
                            if name.endswith("*") or re.search(
                                    r"\\(nonumber|notag)\b", body):
                                entries.append((row_start, row_end, None))
                            else:
                                counters.equation += 1
                                issued_number = counters.equation_number()
                                counters.issued["equation"].add(issued_number)
                                entries.append((row_start, row_end, issued_number))
                        math_rows[span["start"]] = {"end": span["stop"],
                                                    "rows": entries}
                if name in ("figure", "table", "figure*", "table*"):
                    counters.float_ctx.append({
                        "kind": "figure" if name.startswith("figure") else "table",
                        "number": None, "starred": False,
                        "env": id(item),
                    })
            else:
                if stack and stack[-1] == name:
                    stack.pop()
                elif name in stack:
                    while stack and stack[-1] != name:
                        stack.pop()
                    if stack:
                        stack.pop()
                if name in ("figure", "table", "figure*", "table*") \
                        and counters.float_ctx:
                    counters.float_ctx.pop()
            continue

        cmd = item
        name = cmd["name"]

        if name in ("setcounter", "addtocounter"):
            target = (cmd.get("arg") or "").strip()
            try:
                value = int((cmd.get("arg2") or "").strip())
            except ValueError:
                value = None
            if value is not None and target in ("chapter", "section", "subsection",
                                                "subsubsection", "figure", "table", "equation"):
                current = getattr(counters, target)
                setattr(counters, target, value if name == "setcounter" else current + value)
        elif name == "chapter" and not _starred(src, cmd, name):
            counters.chapter += 1
            counters.section = 0
            counters.subsection = 0
            counters.subsubsection = 0
            counters.figure = 0
            counters.table = 0
            counters.equation = 0
        elif name == "section" and not _starred(src, cmd, name):
            if counters.appendix:
                pass
            counters.step_section()
        elif name == "subsection" and not _starred(src, cmd, name):
            counters.step_subsection()
        elif name == "subsubsection" and not _starred(src, cmd, name):
            counters.step_subsubsection()
        elif name == "appendix":
            counters.appendix = True
            counters.chapter = 0
            counters.section = 0
            counters.subsection = 0
            counters.subsubsection = 0
            counters.figure = 0
            counters.table = 0
            counters.equation = 0
        elif name == "caption":
            if counters.float_ctx:
                ctx = counters.float_ctx[-1]
                if not ctx["starred"]:
                    if ctx["kind"] == "figure":
                        counters.figure += 1
                    else:
                        counters.table += 1
                    ctx["number"] = counters.float_number(ctx["kind"])
                    counters.issued[ctx["kind"]].add(ctx["number"])
        elif name == "label":
            key = (cmd.get("arg") or "").strip()
            if not key:
                continue
            ctx_kind, number = _current_target(counters, stack,
                                               cmd["offset"], math_rows)
            if counters.float_ctx and counters.float_ctx[-1]["number"] is None:
                rep.add("LABEL_BEFORE_CAPTION", WARN, offset=cmd["offset"],
                        message="\\label{%s} 写在 \\caption 之前" % key,
                        root_cause="\\label 记的是“当前标签值”，此时浮动体还"
                                   "没有编号，于是它取到上一个图/表（或上一节）"
                                   "的编号。成品里这个引用指向**错误的对象**，"
                                   "而编译器只报一句 Label may have changed",
                        fix="把 \\label 移到 \\caption 之后",
                        evidence="该浮动体的 \\caption 出现在第 %d 行之后"
                                 % cmd["line"], key=key)
            if key in labels:
                labels[key]["duplicate_at"] = cmd["line"]
                rep.add("DUPLICATE_LABEL", ERROR, offset=cmd["offset"],
                        message="标签 %s 重复定义（第 %d 行已定义）"
                                % (key, labels[key]["line"]),
                        root_cause="LaTeX 只保留最后一次定义，"
                                   "先前所有 \\ref 都会静默指向新位置；"
                                   "日志里只有一条容易忽略的 "
                                   "Label `%s' multiply defined" % key,
                        fix="改用唯一键名；若两处都需引用，"
                            "把其中一个改成 %s-b 之类" % key,
                        evidence="同一键名出现两次", key=key)
                continue
            labels[key] = {"key": key, "kind": ctx_kind, "number": number,
                           "file": src.name, "line": cmd["line"],
                           "source_path": src.path, "offset": cmd["offset"]}
            label_order.append(key)
        elif name in REF_CMDS:
            for key in command_ref_keys(cmd):
                refs.append({"key": key, "cmd": name, "file": src.name,
                             "line": cmd["line"], "offset": cmd["offset"],
                             "source_path": src.path, "wants": REF_CMDS[name]})
        elif name in CITE_CMDS:
            for key in _split_keys(cmd.get("arg")):
                cites.append({"key": key, "cmd": name, "file": src.name,
                              "line": cmd["line"], "offset": cmd["offset"]})

    # ---------------------------------------------------------- undefined refs
    for ref in refs:
        rec = labels.get(ref["key"])
        if rec is None and ref["key"] in extra_labels:
            continue
        if rec is None:
            where = ("已定义标签 %d 个（另有 %d 个来自 \\input 子文件）"
                     % (len(labels), len(extra_labels)) if extra_labels
                     else "已定义标签 %d 个" % len(labels))
            rep.add("UNDEFINED_REF", ERROR, offset=ref["offset"],
                    message="\\%s{%s} 没有对应的 \\label" % (ref["cmd"],
                                                            ref["key"]),
                    root_cause="成品里这个位置印出 ??，日志只有一条 "
                               "Reference `%s' undefined；"
                               "编译能通过，所以最容易被漏掉" % ref["key"],
                    fix="确认 \\label{%s} 是否存在、是否拼错、"
                        "是否在 \\caption 之后" % ref["key"],
                    evidence=where,
                    key=ref["key"])
            continue
        if ref["wants"] != "any" and rec["kind"] != ref["wants"]:
            rep.add("REF_KIND_MISMATCH", WARN, offset=ref["offset"],
                    message="\\%s{%s} 指向的是%s（编号 %s），不是公式"
                            % (ref["cmd"], ref["key"],
                               _kind_cn(rec["kind"]), rec["number"]),
                    root_cause="\\eqref 会强制加圆括号并期望一个公式编号，"
                               "指向图/表时括号里的数字对但语义错",
                    fix="改用 \\ref 或 \\autoref，或把 \\label 移到目标公式内",
                    evidence="该标签定义于第 %d 行" % rec["line"],
                    key=ref["key"])

    # ------------------------------------------------------ duplicate/unused
    # One aggregate note rather than one per label: an unused section label is
    # routine and should not be able to bury a real finding.
    used_keys = {r["key"] for r in refs}
    unused = [k for k in label_order if k not in used_keys]
    if unused:
        first = labels[unused[0]]
        shown = "、".join(unused[:6]) + ("…" if len(unused) > 6 else "")
        rep.add("UNUSED_LABEL", NOTE, offset=first["offset"], line=first["line"],
                message="%d 个标签定义了但正文没有引用：%s"
                        % (len(unused), shown),
                root_cause="不是错误；但改稿后遗留的孤立标签会让人误以为"
                           "正文里还有这一项",
                fix="确认是否漏引；若确实不用，删掉对应的 \\label",
                evidence="全文 \\ref 共 %d 处" % len(refs),
                keys=unused)

    # ------------------------------------------------------------- citations
    bib_entries = {}
    bib_issues = []
    for path, content in (bib_texts or {}).items():
        parsed, issues = parse_bib(content, os.path.basename(path))
        for entry in parsed:
            if entry["key"] in bib_entries:
                bib_issues.append({
                    "code": "BIB_DUPLICATE_KEY", "key": entry["key"],
                    "file": entry["file"], "line": entry["line"],
                    "message": "文献键 %s 在 .bib 中重复" % entry["key"]})
            else:
                bib_entries[entry["key"]] = entry
        bib_issues.extend(issues)

    # Parse-level .bib problems were being collected and then dropped on the
    # floor. A repeated key silently makes one entry unreachable, which is the
    # kind of quiet failure this skill is supposed to end.
    for issue in bib_issues:
        rep.add(issue.get("code", "BIB_ISSUE"), WARN, offset=None,
                line=issue.get("line"),
                message=issue.get("message", ""),
                root_cause=".bib 结构问题：bibtex 会跳过或覆盖相关条目，"
                           "成品里对应引用印成 [?] 或指向错误文献",
                fix="修正 .bib 中该条目；改完按 latex→bibtex→latex→latex 重跑",
                evidence="%s 第 %s 行" % (issue.get("file", "refs.bib"),
                                          issue.get("line")),
                key=issue.get("key"))

    cite_sources = {src.path: src}
    for row in cites:
        row["source_path"] = src.path
    for child in include_scans:
        child_src = child["source"]
        cite_sources[child_src.path] = child_src
        for command in child["commands"]:
            if command["name"] in CITE_CMDS:
                for key in _split_keys(command.get("arg")):
                    cites.append({"key": key, "cmd": command["name"], "file": child_src.name,
                                  "line": command["line"], "offset": command["offset"], "source_path": child_src.path})
    manual = {(c.get("arg") or "").strip() for doc in (scan, *include_scans)
              for c in doc["commands"] if c["name"] == "bibitem"}
    cite_reports = {}
    cited = []
    seen = set()
    for cite in cites:
        key = cite["key"]
        if key == "*":
            continue
        if key not in seen:
            seen.add(key)
            cited.append(key)
        # A declared but empty .bib is still a bibliography: every cited key is
        # unresolved. Testing only parsed entries would silently waive this case.
        if (bib_texts or manual) and key not in bib_entries and key not in manual:
            where = cite_reports.setdefault(cite["source_path"], texcheck.Report(cite_sources[cite["source_path"]]))
            where.add("UNDEFINED_CITE", ERROR, offset=cite["offset"],
                    message="\\cite{%s} 在 .bib 中找不到该键" % key,
                    root_cause="成品印出 [?]；日志里的 "
                               "Citation `%s' undefined 说明键名不匹配" % key,
                    fix="核对 .bib 里的键名（区分大小写）；"
                        "若是新增文献，先补条目",
                    evidence=".bib 共 %d 条" % len(bib_entries), key=key)

    for key, entry in sorted(bib_entries.items()):
        if cited and not any(c["key"] == "*" for c in cites) and key not in cited:
            missing = [f for f in BIB_REQUIRED.get(entry["type"].lower(), ())
                       if f not in entry["fields"]]
            note = "（另缺字段 %s）" % "、".join(missing) if missing else ""
            rep.add("UNCITED_BIB_ENTRY", NOTE, offset=None,
                    line=entry["line"],
                    message="文献键 %s 在 .bib 中但正文未引用%s" % (key, note),
                    root_cause="bibtex 只输出被引用的条目，因此它不会出现在"
                               "成品里；写作时容易误以为文献已经引用",
                    fix="需要就补 \\cite{%s}，不需要就删掉该条目" % key,
                    evidence=".bib 第 %d 行" % entry["line"], key=key)

    for entry in bib_entries.values():
        required = BIB_REQUIRED.get(entry["type"].lower(), ())
        missing = [f for f in required if f not in entry["fields"]]
        if missing:
            rep.add("BIB_MISSING_FIELD", WARN, offset=None, line=entry["line"],
                    message="文献 %s（%s）缺必填字段：%s"
                            % (entry["key"], entry["type"],
                               "、".join(missing)),
                    root_cause="成品文献表该处会留空或印出 (?)；"
                               "不同样式对必填字段要求不同，但作者/年份/出处"
                               "缺失在任何样式下都是错的",
                    fix="补齐 %s" % "、".join(missing),
                    evidence=".bib 第 %d 行，类型 @%s"
                             % (entry["line"], entry["type"]),
                    key=entry["key"])

    # ------------------------------------------------- hand-typed references
    hardcoded = _hardcoded_refs(scan, counters)
    for item in hardcoded:
        if item["max"]:
            tail = "但全文只有 %d 个%s" % (item["max"], _kind_cn(item["kind"]))
        else:
            tail = "但全文没有任何%s" % _kind_cn(item["kind"])
        rep.add("HARDCODED_REF_STALE", WARN, offset=item["offset"],
                message="正文手写“%s %s”，%s"
                        % (item["prefix"], item["number"], tail),
                root_cause="手写编号不随浮动体顺序变化。增删一个图表后 "
                           "LaTeX 会静默重排，正文这个数字就错了，"
                           "而编译器不会报任何警告",
                fix="改用 \\ref{...}；若此处确实是引用别人的图，"
                    "加上出处以免误读",
                evidence="%s 类标签共 %d 个，最大编号 %s"
                         % (_kind_cn(item["kind"]), item["max"],
                            item["max"] or "无"))

    data = {
        "documentclass": class_name,
        "chaptered": chaptered,
        "counters": {"chapter": counters.chapter, "section": counters.section,
                     "figure": counters.figure, "table": counters.table,
                     "equation": counters.equation},
        "issued_numbers": {kind: sorted(values) for kind, values in counters.issued.items()},
        "labels": ([labels[k] for k in label_order]
                   + [{"key": k, "kind": v.get("kind"), "number": None,
                       "file": v.get("file"), "line": v.get("line"),
                       "external": True}
                      for k, v in sorted(extra_labels.items())
                      if k not in labels]),
        "refs": refs,
        "cites": cites,
        "cited_keys": cited,
        "bib_entries": [bib_entries[k] for k in sorted(bib_entries)],
        "bib_issues": bib_issues,
        "hardcoded": hardcoded,
        "stats": {
            "labels": len(labels),
            "external_labels": len([k for k in extra_labels if k not in labels]),
            "refs": len(refs),
            "undefined_refs": sum(1 for r in refs
                                  if r["key"] not in labels
                                  and r["key"] not in extra_labels),
            "cites": len(cites),
            "bib_entries": len(bib_entries),
            "hardcoded": len(hardcoded),
        },
    }
    return rep.items + [f for report in cite_reports.values() for f in report.items], data


def _current_target(counters, stack, offset, math_rows=None):
    if counters.float_ctx:
        ctx = counters.float_ctx[-1]
        number = ctx["number"] or counters.float_number(ctx["kind"])
        return ctx["kind"], number
    best = None
    for start, info in (math_rows or {}).items():
        if start <= offset < info["end"] and (best is None or start > best[0]):
            best = (start, info)
    if best is not None:
        info = best[1]
        for row_start, row_end, number in info["rows"]:
            if row_start <= offset < row_end and number:
                return "equation", number
        numbered = [n for _a, _b, n in info["rows"] if n]
        if numbered:
            return "equation", numbered[-1]
        return "equation", counters.equation_number()
    for env in reversed(stack):
        if env in NUMBERED_MATH:
            return "equation", counters.equation_number()
    return "section", counters.section_label()


def _kind_cn(kind):
    return {"figure": "图", "table": "表", "equation": "公式",
            "section": "章节"}.get(kind, kind)


def _split_keys(arg):
    if not arg:
        return []
    return [k.strip() for k in arg.split(",") if k.strip()]


def command_ref_keys(cmd):
    """Resolve one-key references and both endpoints of cref ranges."""
    keys = _split_keys(cmd.get("arg"))
    if cmd["name"] in ("crefrange", "Crefrange"):
        keys.extend(_split_keys(cmd.get("arg2")))
    return keys


def _hardcoded_refs(scan, counters, issued=None):
    """Hand-typed references whose exact issued number cannot exist."""
    src = scan["source"]
    text = src.text
    masked = _mask_non_prose(scan)
    maxima = (dict(counters) if isinstance(counters, dict) else
              {"figure": counters.figure, "table": counters.table,
               "equation": counters.equation})
    found = []
    for pattern, kind, prefix in HARDCODED:
        for match in pattern.finditer(masked):
            raw = match.group(1)
            try:
                number = int(raw)
            except (TypeError, ValueError):
                continue
            groups = match.groups()
            chapter = groups[1] if len(groups) > 1 else None
            candidate = raw + ("." + chapter if chapter else "")
            cap = maxima.get(kind, 0)
            if issued is not None:
                allowed = set(issued.get(kind) or [])
                cap = len(allowed)
                if candidate in allowed:
                    continue
            elif cap and number <= cap:
                continue
            found.append({"kind": kind, "prefix": prefix, "number": candidate,
                          "max": cap, "offset": match.start(),
                          "line": src.pos(match.start())[0]})
    found.sort(key=lambda x: x["offset"])
    return found


def _mask_non_prose(scan):
    """Blank out comments, verbatim, math and command arguments.

    A number inside `$...$` or inside `\\label{eq:5}` is not a hand-typed
    cross-reference, and counting it as one would bury the real hits.
    """
    text = list(scan["source"].text)
    spans = []
    for comment in scan["comments"]:
        spans.append((comment["start"], comment["end"]))
    for verb in scan["verbatim"]:
        spans.append((verb["start"], verb["end"]))
    for span in scan["math"]:
        spans.append((span["start"], span["end"]))
    for span in texcheck.env_spans(scan):
        if span["name"] in ("equation", "equation*", "align", "align*"):
            spans.append((span["start"], span["stop"]))
    for cmd in scan["commands"]:
        if cmd.get("arg") is None:
            continue
        src_text = scan["source"].text
        i = cmd["offset"] + 1 + len(cmd["name"])
        # skip optional args, then mask exactly one balanced {...} group
        while i < len(src_text) and src_text[i] in " \t\r\n":
            i += 1
        if i < len(src_text) and src_text[i] == "[":
            depth = 0
            while i < len(src_text):
                if src_text[i] == "[":
                    depth += 1
                elif src_text[i] == "]":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            while i < len(src_text) and src_text[i] in " \t\r\n":
                i += 1
        if i >= len(src_text) or src_text[i] != "{":
            continue
        depth, j = 0, i
        while j < len(src_text):
            if src_text[j] == "\\":
                j += 2
                continue
            if src_text[j] == "{":
                depth += 1
            elif src_text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        spans.append((i, min(j + 1, len(src_text))))
    for start, end in spans:
        for i in range(max(0, start), min(len(text), end)):
            if text[i] != "\n":
                text[i] = " "
    return "".join(text)


# --------------------------------------------------------------------- .bib
BIB_START = re.compile(r"@\s*(\w+)\s*([{(])\s*([^,\s]+)\s*,", re.I)


def parse_bib(content, filename="refs.bib"):
    """Parse .bib into entries with fields; report entries that cannot parse."""
    entries, issues = [], []
    for match in BIB_START.finditer(content):
        entry_type = match.group(1)
        open_ch = match.group(2)
        key = match.group(3)
        if entry_type.lower() in ("comment", "string", "preamble"):
            continue
        close_ch = "}" if open_ch == "{" else ")"
        body_start = match.end()
        depth = 1
        i = body_start
        while i < len(content):
            ch = content[i]
            if ch == "\x5c":
                i += 2
                continue
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    break
            i += 1
        closed = i < len(content) and content[i] == close_ch and depth == 0
        body = content[body_start:i]
        line = content.count("\n", 0, match.start()) + 1
        fields = _bib_fields(body)
        if not closed:
            issues.append({"code": "BIB_UNCLOSED_ENTRY", "key": key,
                           "file": filename, "line": line,
                           "message": "文献 %s 的条目括号未闭合" % key})
        if not fields:
            issues.append({"code": "BIB_EMPTY_ENTRY", "key": key,
                           "file": filename, "line": line,
                           "message": "文献 %s 没有可解析的字段" % key})
        entries.append({"key": key, "type": entry_type, "fields": fields,
                        "file": filename, "line": line})
    if not entries and content.strip():
        issues.append({"code": "BIB_NO_ENTRIES", "key": "", "file": filename,
                       "line": 1,
                       "message": ".bib 文件非空，但没有解析出任何 @type{key, 条目"})
    return entries, issues


def _bib_fields(body):
    fields = {}
    for match in re.finditer(r"([A-Za-z][\w-]*)\s*=\s*", body):
        name = match.group(1).lower()
        i = match.end()
        if i >= len(body):
            continue
        ch = body[i]
        if ch == "{":
            depth, j = 0, i
            while j < len(body):
                if body[j] == "{":
                    depth += 1
                elif body[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            value = body[i + 1:j]
        elif ch == '"':
            j = body.find('"', i + 1)
            value = body[i + 1:j] if j > 0 else ""
        else:
            j = i
            while j < len(body) and body[j] not in ",\n":
                j += 1
            value = body[i:j]
        if name in ("key",):
            continue
        fields[name] = value.strip()
    return fields
