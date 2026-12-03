"""Compare an original manuscript with a revised one, and say what moved.

"改得对" has two halves. The first is mechanical: does the revised source
still resolve, still compile, still have matching column counts -- that is
check.py and build.py. The second is semantic and has no compiler:

    the number changed from 53.1 to 53.4, and nobody can tell whether that
    was a correction or a typo.

So this module does not judge. It pairs the two versions by *sentence
context*, reports every place where the same sentence now carries a different
number, a retargeted \\ref, a different formula or a renamed section, and lets
the author confirm. What it does add is a signal that matters: whether the
change is *annotated*. A value that changed with no comment, no \\todo and no
note nearby is the one that ships by accident.

Alignment is by context rather than by position, because inserting one
paragraph would otherwise shift every subsequent comparison and produce a diff
that is 90% noise. Two runs of the same sentence are disambiguated by their
occurrence index.
"""

import difflib
import re

import texcheck
import texrefs

ERROR = texcheck.ERROR
WARN = texcheck.WARN
NOTE = texcheck.NOTE

NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?![\w])")
UNITS = ("%", "ms", "us", "s", "GB", "MB", "KB", "AP", "mAP", "FPS", "fps",
         "cm", "mm", "pt", "em", "x", "倍", "万", "亿")
ANNOTATION_HINTS = ("改", "修正", "调整", "更新", "TODO", "todo", "FIXME",
                    "fix", "note", "注", "调", "替换", "更正")


def _number_units(scan):
    """Every number that survives in prose, with its sentence context.

    `context` is kept verbatim for display. `ctx_key` is the same text with
    digits flattened to `#`, and it is what matching uses. Without that
    flattening, changing one number rewrites the context of every number after
    it in the same sentence, and a one-value edit shows up as "the sentence was
    deleted and a new one written" -- which is exactly the unhelpful diff this
    module exists to avoid.
    """
    src = scan["source"]
    masked = texrefs._mask_non_prose(scan)
    # Context is a *key*, so anything whose length depends on editing must be
    # blanked at equal length before the window is cut:
    #   command names  -- "\section" vs "\subsection" shifts the window;
    #   brace groups   -- a renamed section title shifts it too.
    # Both become spaces, so after whitespace collapsing the two versions of
    # an unchanged sentence produce the same key.
    prose = re.sub(r"\\[A-Za-z]+\*?", lambda m: " " * len(m.group(0)), masked)
    for _ in range(3):
        prose = re.sub(r"\{[^{}]*\}", lambda m: " " * len(m.group(0)), prose)
    units = []
    for match in NUMBER.finditer(prose):
        start = match.start()
        before = prose[max(0, start - 40):start]
        after = prose[match.end():match.end() + 8]
        context = re.sub(r"\s+", " ", before).strip()
        unit = ""
        stripped = after.lstrip()
        for candidate in sorted(UNITS, key=len, reverse=True):
            if stripped.startswith(candidate):
                unit = candidate
                break
        units.append({
            "value": match.group(),
            "unit": unit,
            "context": context,
            "ctx_key": re.sub(r"\d+(?:\.\d+)?", "#", context),
            "offset": start,
            "line": src.pos(start)[0],
        })
    return units


def _keyed(items):
    counts = {}
    out = {}
    for item in items:
        ctx = item["ctx_key"]
        index = counts.get(ctx, 0)
        counts[ctx] = index + 1
        out[(ctx, index)] = item
    return out


def _annotated(scan, line):
    """Does the revised source explain itself anywhere near this line?"""
    src = scan["source"]
    for probe in (line, line - 1, line + 1):
        if probe < 1:
            continue
        text = src.line_text(probe)
        hash_at = text.find("%")
        if hash_at < 0:
            continue
        comment = text[hash_at:]
        if any(hint in comment for hint in ANNOTATION_HINTS):
            return True
    return False


def _refs_list(scan):
    out = []
    for cmd in scan["commands"]:
        if cmd["name"] in texrefs.REF_CMDS and cmd.get("arg"):
            for key in texrefs.command_ref_keys(cmd):
                out.append({"cmd": cmd["name"], "key": key,
                            "line": cmd["line"], "offset": cmd["offset"]})
    return out


def _cites_list(scan):
    out = []
    for cmd in scan["commands"]:
        if cmd["name"] in texrefs.CITE_CMDS and cmd.get("arg"):
            for key in texrefs._split_keys(cmd["arg"]):
                out.append({"key": key, "line": cmd["line"],
                            "offset": cmd["offset"]})
    return out


def _math_list(scan):
    src = scan["source"]
    out = []
    for span in texcheck.math_regions(scan):
        body = src.text[span["start"]:span["end"]]
        norm = re.sub(r"\s+", "", body)
        out.append({"body": body, "norm": norm, "line": span["line"],
                    "offset": span["start"], "kind": span["kind"]})
    return out


def _sections_list(scan):
    src = scan["source"]
    out = []
    for cmd in scan["commands"]:
        if cmd["name"] not in ("section", "subsection", "subsubsection",
                               "chapter", "caption"):
            continue
        tail = src.text[cmd["offset"]:]
        match = re.match(r"\\[A-Za-z]+\*?\s*\{", tail)
        if not match:
            continue
        start = cmd["offset"] + match.end()
        depth, end = 1, start
        while end < len(src.text):
            if src.text[end] == "{":
                depth += 1
            elif src.text[end] == "}":
                depth -= 1
                if depth == 0:
                    break
            end += 1
        out.append({"level": cmd["name"], "title": src.text[start:end].strip(),
                    "line": cmd["line"], "offset": cmd["offset"]})
    return out


def compare(old_scan, new_scan):
    """Return (findings, summary) for original vs revised."""
    rep = texcheck.Report(new_scan["source"])
    findings = []

    old_units = _keyed(_number_units(old_scan))
    new_units = _keyed(_number_units(new_scan))
    changes = 0

    raw_changes = []
    for key, new_item in sorted(new_units.items(),
                                key=lambda kv: kv[1]["offset"]):
        old_item = old_units.get(key)
        if old_item is None:
            continue
        if old_item["value"] == new_item["value"]:
            continue
        raw_changes.append({
            "code": "VALUE_CHANGED",
            "severity": WARN,
            "category": "needs_review",
            "file": new_scan["source"].name,
            "line": new_item["line"],
            "col": None,
            "snippet": _snippet(new_scan, new_item["line"]),
            "root_cause": "编译器不会提示这种改动；若是有意更正则无妨，"
                          "若是重新生成时的意外漂移，成品与结论都会错",
            "fix": "确认 %s 是最终值；若是更正，在改稿说明或脚注里留一句原因"
                   % new_item["value"],
            "evidence": "原文第 %d 行 → 改稿第 %d 行，上下文相同"
                        % (old_item["line"], new_item["line"]),
            "old": old_item["value"],
            "new": new_item["value"],
            "unit": new_item["unit"] or old_item["unit"],
            "annotated": _annotated(new_scan, new_item["line"]),
        })

    # One explained change explains every place it shows up: if the prose says
    # "53.4 (修正：...)", the table cell holding the same 53.4 does not need its
    # own comment, and flagging it separately is the kind of noise that teaches
    # authors to ignore the whole report.
    explained = {(c["old"], c["new"]) for c in raw_changes if c["annotated"]}
    for change in raw_changes:
        if (change["old"], change["new"]) in explained:
            change["annotated"] = True
        change["severity"] = NOTE if change["annotated"] else WARN
        change["message"] = "同一句里的数值由 %s 变为 %s%s" % (
            change["old"], change["new"],
            "（附近有注释说明）" if change["annotated"] else "（未注明原因）")
        findings.append(change)
    changes = len(raw_changes)

    # numbers that exist only in the original: their sentence was rewritten
    for key, old_item in sorted(old_units.items(),
                                key=lambda kv: kv[1]["offset"]):
        if key in new_units:
            continue
        findings.append({
            "code": "VALUE_REMOVED",
            "severity": NOTE,
            "category": "needs_review",
            "file": new_scan["source"].name,
            "line": None,
            "col": None,
            "snippet": old_item["context"][-60:],
            "message": "原文中 %s%s 这一处数值所在的句子在改稿里已不存在"
                       % (old_item["value"], old_item["unit"]),
            "root_cause": "可能是整段重写，也可能是误删了本该保留的结果",
            "fix": "确认该结果是否仍需在正文出现",
            "evidence": "原文第 %d 行" % old_item["line"],
            "old": old_item["value"],
            "new": None,
        })

    # refs / cites / math / sections: aligned by sequence
    findings.extend(_seq_findings(
        _refs_list(old_scan), _refs_list(new_scan), new_scan,
        keyfn=lambda r: "%s:%s" % (r["cmd"], r["key"]),
        code="REF_RETARGETED", label="交叉引用",
        fmt=lambda r: "\\%s{%s}" % (r["cmd"], r["key"])))
    findings.extend(_seq_findings(
        _cites_list(old_scan), _cites_list(new_scan), new_scan,
        keyfn=lambda r: r["key"], code="CITE_CHANGED", label="文献引用",
        fmt=lambda r: "\\cite{%s}" % r["key"]))
    findings.extend(_seq_findings(
        _math_list(old_scan), _math_list(new_scan), new_scan,
        keyfn=lambda r: r["norm"], code="MATH_CHANGED", label="公式",
        fmt=lambda r: r["body"][:50]))
    findings.extend(_seq_findings(
        _sections_list(old_scan), _sections_list(new_scan), new_scan,
        keyfn=lambda r: "%s|%s" % (r["level"], re.sub(r"\s+", "", r["title"])),
        code="SECTION_RENAMED", label="小节标题",
        fmt=lambda r: r["title"][:60]))

    order = {ERROR: 0, WARN: 1, NOTE: 2}
    findings.sort(key=lambda f: (order.get(f["severity"], 3),
                                 f["line"] or 0))
    summary = {
        "value_changes": changes,
        "value_removed": sum(1 for f in findings if f["code"] == "VALUE_REMOVED"),
        "ref_changes": sum(1 for f in findings if f["code"] == "REF_RETARGETED"),
        "cite_changes": sum(1 for f in findings if f["code"] == "CITE_CHANGED"),
        "math_changes": sum(1 for f in findings if f["code"] == "MATH_CHANGED"),
        "section_changes": sum(1 for f in findings
                               if f["code"] == "SECTION_RENAMED"),
        # Only numeric drift needs an explanation to be trustworthy: a renamed
        # section or a retargeted \ref is visible in the diff itself, while a
        # number that quietly moved is indistinguishable from a typo.
        "unannotated": sum(1 for f in findings
                           if f["code"] == "VALUE_CHANGED"
                           and not f.get("annotated")),
        "numbers_compared": len(new_units),
    }
    return findings, summary


def _snippet(scan, line):
    text = scan["source"].line_text(line).strip()
    return text[:90] + ("..." if len(text) > 90 else "")


def _seq_findings(old, new, new_scan, keyfn, code, label, fmt):
    """Align two ordered lists and report replacements and removals."""
    old_keys = [keyfn(x) for x in old]
    new_keys = [keyfn(x) for x in new]
    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            pairs = zip(old[i1:i2], new[j1:j2])
            for old_item, new_item in pairs:
                out.append({
                    "code": code,
                    "severity": WARN,
                    "category": "needs_review",
                    "file": new_scan["source"].name,
                    "line": new_item["line"],
                    "col": None,
                    "snippet": _snippet(new_scan, new_item["line"]),
                    "message": "%s由 %s 改为 %s"
                               % (label, fmt(old_item), fmt(new_item)),
                    "root_cause": "%s 变了，意味着指向的目标变了；"
                                  "若目标本身也变了，成品可能指向错误对象" % label,
                    "fix": "确认新目标正确；若只是位置调整，"
                           "用 \\label 而非手写编号",
                    "evidence": "原文第 %d 行 → 改稿第 %d 行"
                                % (old_item["line"], new_item["line"]),
                })
            if len(old[i1:i2]) != len(new[j1:j2]):
                for new_item in new[j1:j2][len(old[i1:i2]):]:
                    out.append({
                        "code": code + "_ADDED",
                        "severity": NOTE,
                        "category": "needs_review",
                        "file": new_scan["source"].name,
                        "line": new_item["line"],
                        "col": None,
                        "snippet": _snippet(new_scan, new_item["line"]),
                        "message": "改稿新增了%s %s"
                                   % (label, fmt(new_item)),
                        "root_cause": "新增引用/公式本身不是问题，"
                                      "但要确认它指向的目标确实存在",
                        "fix": "用 check 流程确认该目标有对应 \\label",
                        "evidence": "改稿第 %d 行" % new_item["line"],
                    })
        elif tag == "delete":
            for old_item in old[i1:i2]:
                out.append({
                    "code": code + "_REMOVED",
                    "severity": NOTE,
                    "category": "needs_review",
                    "file": new_scan["source"].name,
                    "line": None,
                    "col": None,
                    "snippet": fmt(old_item)[:90],
                    "message": "改稿删掉了%s %s" % (label, fmt(old_item)),
                    "root_cause": "删除后原文依赖该处的结论可能失去支撑",
                    "fix": "确认删除是有意的，且正文没有残留的指代",
                    "evidence": "原文第 %d 行" % old_item["line"],
                })
    return out
