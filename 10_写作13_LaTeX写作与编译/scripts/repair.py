"""Deterministic repair planning and application for LaTeX sources.

Scope boundary: this module only edits TeX *syntax* that a deterministic rule
can prove wrong and fix locally (an unescaped `_` in text mode, a package that
is used but never loaded, a `\\title` without `\\maketitle`). It never rewrites
numbers, symbols, claims or table content -- those need author intent.

Every repair records the exact before/after text, a confidence class and the
evidence it was derived from, so the whole operation is auditable, reviewable
and reversible. Repair is applied to a copy, never to the caller's input tree.
"""
import difflib
import json
import os
import re
import shutil
from pathlib import Path

SAFE, REVIEW, MANUAL = "safe", "review", "manual"

# Only codes with a deterministic, local, reversible edit are listed here.
CONFIDENCE = {
    "UNDERSCORE_IN_TEXT": SAFE,
    "CARET_IN_TEXT": SAFE,
    "MISPLACED_ALIGN": SAFE,
    "UNDEFINED_COMMAND": SAFE,
    "MISSING_PACKAGE": SAFE,
    "HYPERREF_ORDER": SAFE,
    "TITLE_NOT_PRINTED": SAFE,
    "REF_KIND_MISMATCH": SAFE,
    "CITE_WITHOUT_BIBLIOGRAPHY": REVIEW,
    "LEFT_RIGHT_UNBALANCED": REVIEW,
    "TABULAR_COL_MISMATCH": MANUAL,
    "UNCLOSED_ENV": MANUAL,
    "ENV_MISMATCH": MANUAL,
    "UNBALANCED_BRACE": MANUAL,
    "EXTRA_BRACE": MANUAL,
}

CHAR_FIXES = {
    "UNDERSCORE_IN_TEXT": ("_", "\\_", "文本模式的下划线必须转义，否则 TeX 会切进数学模式并报 Missing $ inserted"),
    "CARET_IN_TEXT": ("^", "\\^{}", "^ 在文本模式是上标命令，必须写成 \\^{} 或放进数学模式"),
    "MISPLACED_ALIGN": ("&", "\\&", "& 在表格/对齐环境之外是非法对齐符，文本中的字面 & 必须转义"),
}

RE_DOCUMENTCLASS = re.compile(r"^\s*\\documentclass")
RE_USEPACKAGE = re.compile(r"^\s*\\usepackage(\[[^\]]*\])?\{([^}]*)\}")
RE_BEGIN_DOC = re.compile(r"^\s*\\begin\{document\}")


def _norm(path):
    return Path(path)


def _read(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8-replace"


def _lines_of(text):
    """Split on LF only; keepends so byte layout survives a round trip."""
    return text.splitlines(keepends=True)


def _locate_char(text, col, ch):
    """Find ch in text at/near the reported 1-based column, skipping escaped ones."""
    idx = max(0, (col or 1) - 1)
    if idx < len(text) and text[idx] == ch and not (idx > 0 and text[idx - 1] == "\\"):
        return idx
    for i, c in enumerate(text):
        if c == ch and not (i > 0 and text[i - 1] == "\\"):
            return i
    return None


def _preamble_anchor(lines):
    """Line index (0-based) after which new preamble lines should be inserted."""
    last_pkg = None
    doc = None
    for i, ln in enumerate(lines):
        if RE_USEPACKAGE.match(ln):
            last_pkg = i
        if RE_BEGIN_DOC.match(ln) and doc is None:
            doc = i
            break
    if last_pkg is not None:
        return last_pkg
    if doc is not None:
        return max(0, doc - 1)
    return 0


def _pkg_from_message(message):
    m = re.search(r"属于宏包\s*([A-Za-z0-9_@\-]+)", message or "")
    if m:
        return m.group(1)
    m = re.search(r"\\usepackage\{([A-Za-z0-9_@\-]+)\}", message or "")
    return m.group(1) if m else None


def _candidate_cmd(finding):
    ev = finding.get("evidence") or ""
    m = re.search(r"候选[：:]\s*\[([^\]]*)\]", ev)
    if m:
        names = re.findall(r"[A-Za-z][A-Za-z0-9_@]*", m.group(1))
        if names:
            return names[0]
    msg = finding.get("message") or ""
    m = re.search(r"命令\s*\\([A-Za-z][A-Za-z0-9_@]*)", msg)
    return None


def plan(findings, src_root):
    """Turn deterministic findings into a list of repair proposals."""
    repairs = []
    seq = 0
    for f in findings or []:
        code = f.get("code")
        conf = CONFIDENCE.get(code)
        if conf is None:
            continue
        src = f.get("_source_abs") or os.path.join(str(src_root), f.get("file") or "")
        if not os.path.isfile(src):
            continue
        text, _enc = _read(src)
        lines = _lines_of(text)
        line_no = f.get("line") or 0
        if not (1 <= line_no <= len(lines)):
            continue
        raw_line = lines[line_no - 1]
        eol = "\n" if raw_line.endswith("\n") else ""
        body = raw_line[:-1] if eol else raw_line
        col = f.get("col")

        seq += 1
        rid = "R%03d" % seq
        entry = {
            "id": rid, "code": code, "confidence": conf,
            "file": os.path.relpath(src, str(src_root)).replace(os.sep, "/"),
            "line": line_no, "col": col,
            "rationale": (f.get("root_cause") or f.get("message") or "").strip(),
            "evidence": (f.get("evidence") or "").strip(),
            "applied": False, "skip_reason": None,
        }

        if code in CHAR_FIXES:
            ch, new, why = CHAR_FIXES[code]
            idx = _locate_char(body, col, ch)
            if idx is None:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="该行未找到目标字符，定位已失效")
                repairs.append(entry)
                continue
            entry.update(kind="replace_char", before=ch, after=new,
                         rationale=why, col=idx + 1)
            repairs.append(entry)
            continue

        if code == "UNDEFINED_COMMAND":
            cand = _candidate_cmd(f)
            msg = f.get("message") or ""
            m = re.search(r"命令\s*\\([A-Za-z][A-Za-z0-9_@]*)", msg)
            wrong = m.group(1) if m else None
            if not (cand and wrong) or ("\\" + wrong) not in body:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="缺少可证实的候选命令名，留给人工确认")
                repairs.append(entry)
                continue
            entry.update(kind="replace_text", before="\\" + wrong, after="\\" + cand,
                         rationale="命令 \\%s 与已知命令 \\%s 仅差一个字符，按候选替换"
                                   % (wrong, cand))
            repairs.append(entry)
            continue

        if code == "MISSING_PACKAGE":
            pkg = _pkg_from_message(f.get("message"))
            loaded = set()
            for ln in lines:
                m = RE_USEPACKAGE.match(ln)
                if m:
                    loaded.update(x.strip() for x in m.group(2).split(",") if x.strip())
            if not pkg or pkg in loaded:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="宏包名缺失或已加载，无需插入")
                repairs.append(entry)
                continue
            anchor = _preamble_anchor(lines)
            entry.update(kind="insert_line", before=None,
                         after="\\usepackage{%s}" % pkg, at_line=anchor + 1,
                         anchor_text=lines[anchor].strip(), anchor_mode="after",
                         rationale="命令属于宏包 %s，导言区未加载；在既有 usepackage 之后插入" % pkg)
            repairs.append(entry)
            continue

        if code == "HYPERREF_ORDER":
            target = None
            for i, ln in enumerate(lines):
                if RE_USEPACKAGE.match(ln) and "hyperref" in ln:
                    target = i
                    break
            doc = next((i for i, ln in enumerate(lines) if RE_BEGIN_DOC.match(ln)), None)
            if target is None or doc is None or target > doc:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="未找到可移动的 hyperref 行或文档起点")
                repairs.append(entry)
                continue
            entry.update(kind="move_line", before=body, after=body,
                         from_line=target + 1, at_line=doc,
                         rationale="hyperref 需在大多数重定义宏包之后加载；移到导言区末尾")
            repairs.append(entry)
            continue

        if code == "TITLE_NOT_PRINTED":
            doc = next((i for i, ln in enumerate(lines) if RE_BEGIN_DOC.match(ln)), None)
            if doc is None:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="未找到 \\begin{document}")
                repairs.append(entry)
                continue
            entry.update(kind="insert_line", before=None, after="\\maketitle",
                         at_line=doc + 1,
                         anchor_text=lines[doc].strip(), anchor_mode="after",
                         rationale="已有 \\title 但没有 \\maketitle，标题不会出现在成品里")
            repairs.append(entry)
            continue

        if code == "REF_KIND_MISMATCH":
            if "\\eqref" not in body:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="该行未找到 \\eqref")
                repairs.append(entry)
                continue
            entry.update(kind="replace_text", before="\\eqref", after="\\ref",
                         rationale="目标标签不是公式，\\eqref 会产出错误的括号形式")
            repairs.append(entry)
            continue

        if code == "CITE_WITHOUT_BIBLIOGRAPHY":
            bibs = sorted(p for p in _norm(src_root).rglob("*.bib") if p.is_file())
            if len(bibs) != 1:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="未找到唯一 .bib，无法确定文献库名")
                repairs.append(entry)
                continue
            end = next((i for i, ln in enumerate(lines) if "\\end{document}" in ln), None)
            if end is None:
                entry.update(kind="none", before=None, after=None,
                             skip_reason="未找到 \\end{document}")
                repairs.append(entry)
                continue
            stem = bibs[0].stem
            entry.update(kind="insert_block", before=None,
                         after=["\\bibliographystyle{plain}", "\\bibliography{%s}" % stem],
                         at_line=end,
                         anchor_text=lines[end].strip(), anchor_mode="before",
                         rationale="存在 \\cite 但无文献表命令；按唯一 .bib 补标准文献表（样式需作者确认）")
            repairs.append(entry)
            continue

        # Remaining codes are recorded but deliberately not auto-applied.
        entry.update(kind="none", before=None, after=None,
                     skip_reason="该类问题需要作者意图，不自动改写")
        repairs.append(entry)
    return repairs


def _anchor_index(lines, rep):
    """Resolve an insertion point by content, not by a stale line number.

    Earlier repairs in the same batch may have added or removed lines, so the
    line number a rule computed while reading the original file can be off by
    the time the insertion runs. Matching the anchor text is immune to that.
    """
    anchor = rep.get("anchor_text")
    if anchor:
        for i, ln in enumerate(lines):
            if ln.strip() == anchor:
                return i + 1 if rep.get("anchor_mode", "after") == "after" else i
    at = rep.get("at_line")
    return int(at) if at is not None else None


def _apply_one(lines, rep):
    """Apply a single repair in place. Returns True when something changed."""
    kind = rep.get("kind")
    if kind == "replace_char":
        i = (rep["line"] or 1) - 1
        if not (0 <= i < len(lines)):
            return False
        raw = lines[i]
        eol = "\n" if raw.endswith("\n") else ""
        body = raw[:-1] if eol else raw
        idx = _locate_char(body, rep.get("col"), rep["before"])
        if idx is None:
            return False
        lines[i] = body[:idx] + rep["after"] + body[idx + 1:] + eol
        return True
    if kind == "replace_text":
        i = (rep["line"] or 1) - 1
        if not (0 <= i < len(lines)) or rep["before"] not in lines[i]:
            return False
        lines[i] = lines[i].replace(rep["before"], rep["after"], 1)
        return True
    if kind == "insert_line":
        at = _anchor_index(lines, rep)
        if at is None or not (0 <= at <= len(lines)):
            return False
        lines.insert(at, rep["after"] + "\n")
        return True
    if kind == "insert_block":
        at = _anchor_index(lines, rep)
        if at is None or not (0 <= at <= len(lines)):
            return False
        block = [x + "\n" for x in rep["after"]]
        lines[at:at] = block
        return True
    if kind == "move_line":
        frm = int(rep.get("from_line") or 0) - 1
        to = int(rep.get("at_line") or 0)
        if not (0 <= frm < len(lines)):
            return False
        moved = lines.pop(frm)
        if frm < to:
            to -= 1
        to = max(0, min(to, len(lines)))
        lines.insert(to, moved)
        return True
    return False


def apply(repairs, src_root, dst_root, include_review=False, only_files=None,
          sources=None):
    """Copy the tree, apply accepted repairs, and report exactly what changed.

    `sources`, when given, is the exact list of relative paths to copy (the set
    the harness already staged). Copying only that set keeps the repaired tree
    inside the same size budget as the delivery copy instead of duplicating a
    multi-hundred-megabyte figure directory.
    """
    src_root = _norm(src_root)
    dst_root = _norm(dst_root)
    if dst_root.exists():
        shutil.rmtree(dst_root)
    copied = []
    if sources is None:
        shutil.copytree(src_root, dst_root)
        copied = sorted(str(p.relative_to(dst_root)).replace(os.sep, "/")
                        for p in dst_root.rglob("*") if p.is_file())
    else:
        dst_root.mkdir(parents=True)
        for rel in sources:
            origin = src_root / rel
            if not origin.is_file():
                continue
            goal = dst_root / rel
            goal.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origin, goal)
            copied.append(rel)

    accepted, skipped = [], []
    for rep in repairs:
        if rep.get("kind") == "none":
            skipped.append(rep)
            continue
        if rep["confidence"] == REVIEW and not include_review:
            rep["skip_reason"] = "review 级修复需显式 --include-review 才应用"
            skipped.append(rep)
            continue
        if rep["confidence"] == MANUAL:
            rep["skip_reason"] = "manual 级问题不做自动改写"
            skipped.append(rep)
            continue
        if only_files and rep["file"] not in only_files:
            skipped.append(rep)
            continue
        accepted.append(rep)

    by_file = {}
    for rep in accepted:
        by_file.setdefault(rep["file"], []).append(rep)

    patches, changed = [], []
    for rel, reps in sorted(by_file.items()):
        target = dst_root / rel
        if not target.is_file():
            for rep in reps:
                rep["skip_reason"] = "目标文件不存在"
                skipped.append(rep)
            continue
        before_text, enc = _read(target)
        lines = _lines_of(before_text)
        # Two phases. Phase 1 edits that keep the line count (character/text
        # replacement and line moves) run first, highest line first, so that
        # every 1-based finding line still points at the original content.
        # Phase 2 adds lines, highest anchor first, so earlier anchors stay
        # valid for the whole batch.
        phase1 = [r for r in reps if r.get("kind") in ("replace_char", "replace_text", "move_line")]
        phase2 = [r for r in reps if r.get("kind") in ("insert_line", "insert_block")]
        phase1.sort(key=lambda r: (r.get("from_line") or r.get("line") or 0,
                                   r.get("col") or 0), reverse=True)
        phase2.sort(key=lambda r: r.get("at_line") or 0, reverse=True)
        for rep in phase1 + phase2:
            try:
                ok = _apply_one(lines, rep)
            except Exception as exc:  # never let one repair abort the batch
                rep["skip_reason"] = "应用异常：%s: %s" % (type(exc).__name__, exc)
                ok = False
            rep["applied"] = bool(ok)
            if not ok:
                if not rep.get("skip_reason"):
                    rep["skip_reason"] = "定位失效，未做修改"
                skipped.append(rep)
        after_text = "".join(lines)
        if after_text != before_text:
            out_enc = enc if enc in ("utf-8", "gb18030", "latin-1") else "utf-8"
            with open(str(target), "w", encoding=out_enc, newline="") as fh:
                fh.write(after_text)
            changed.append(rel)
            diff = difflib.unified_diff(
                before_text.splitlines(True), after_text.splitlines(True),
                fromfile="a/" + rel, tofile="b/" + rel, n=3)
            patches.extend(diff)

    applied = [r for r in accepted if r.get("applied")]
    return {
        "project_root": str(dst_root),
        "files_changed": changed,
        "files_copied": len(copied),
        "applied": applied,
        "skipped": skipped,
        "patch": "".join(patches),
        "counts": {
            "planned": len(repairs),
            "applied": len(applied),
            "skipped": len(skipped),
            "files_changed": len(changed),
        },
    }


def summarise(report):
    """One-line, human-facing summary of an apply report."""
    c = report.get("counts", {})
    return ("repair: planned=%d applied=%d skipped=%d files=%d"
            % (c.get("planned", 0), c.get("applied", 0),
               c.get("skipped", 0), c.get("files_changed", 0)))
