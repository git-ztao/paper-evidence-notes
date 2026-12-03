"""Harbor entry point: /input -> /app/output.

The order mirrors how the four requirements nest:

  1. scan      -- build the positioned state every later step needs;
  2. check     -- structural problems, which decide whether it compiles;
  3. resolve   -- refs, cites and numbering, which decide whether it is right;
  4. build     -- compile for real when an engine exists, otherwise plan the
                  round sequence and say plainly that nothing was compiled;
  5. repair    -- apply only the deterministic, provable syntax fixes to a
                  copy (`project-001/`), re-check the copy, and publish both
                  the patch and the before/after counts;
  6. diff      -- when an original and a revision are both supplied, report
                  what changed and whether the change explains itself;
  7. manifest  -- the facts someone else needs to reproduce the product.

Nothing is claimed that was not observed. `status` is derived from a four-rung
verification ladder (`verification.level`): 4 compiled to a validated PDF,
3 repaired and re-checked clean, 2 static-clean, 1 problems remain. Rung 1 is
always `partial`; rungs 3 and 4 are `success`; rung 2 needs an explicit opt-in
because nothing about the product was ever proven. Each rung names what it
proved. `repro.verified` is false whenever no log exists to back it.
"""

import argparse
import io
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import texbuild                                            # noqa: E402
import texcheck                                            # noqa: E402
import texdiff                                             # noqa: E402
import texrefs                                             # noqa: E402
import texrep                                              # noqa: E402
import texscan                                             # noqa: E402
import report as report_mod                                # noqa: E402
import project                                             # noqa: E402
import repair as repair_mod                                # noqa: E402

VERSION = "3.0.0"
NAME = "latex-build-checker"

REVISED_HINTS = ("revised", "revision", "fixed", "new", "draft", "改",
                 "修订", "修改", "v2", "v3")
ORIGINAL_HINTS = ("original", "orig", "before", "old", "初稿", "原稿", "原始")


def _read_json(path):
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def find_tex(root, case):
    """All .tex under root, plus a guess at which one is the main file."""
    named = []
    raw = json.dumps(case, ensure_ascii=False) if case else ""
    for token in raw.replace('"', " ").replace(",", " ").split():
        if token.lower().endswith(".tex"):
            cand = token if os.path.isabs(token) else os.path.join(root, token)
            if os.path.exists(cand):
                named.append(os.path.abspath(cand))
    if named:
        # Named sources are selection hints; still inventory supported children.
        named = [p for p in named if project.in_dir(p, root)]
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in project.BLOCK_DIR and not d.startswith("project-")
                       and not project.linked(Path(dirpath) / d)]
        for name in filenames:
            if name.lower().endswith(".tex") and not project.linked(Path(dirpath) / name):
                found.append(os.path.join(dirpath, name))
    return sorted(set(found + named))


def pick_main(tex_files):
    """Select real \\documentclass commands, never commented-out decoys."""
    mains = []
    for path in tex_files:
        try:
            scan = texscan.scan_file(path)
        except OSError:
            continue
        if any(cmd["name"] == "documentclass" for cmd in scan["commands"]):
            mains.append((os.path.getsize(path), path, scan["source"].text))
    if not mains:
        return None, []
    mains.sort(key=lambda item: -item[0])
    return mains[0][1], [item[1] for item in mains]


def engine_from_source(scan):
    """Respect a TeX-shop magic comment before applying package heuristics."""
    prologue = "\n".join(scan["source"].text.splitlines()[:30])
    match = re.search(r"(?im)^\s*%\s*!TEX\s+(?:program|engine)\s*=\s*([^\r\n]+)", prologue)
    if match:
        value = match.group(1).strip().lower()
        for name in texbuild.ENGINES:
            if re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(name), value):
                return name
    for cmd in scan["commands"]:
        arg = cmd.get("arg") or ""
        if cmd["name"] in ("setmainfont", "setsansfont", "setCJKmainfont"):
            return "xelatex"
        if cmd["name"] in ("usepackage", "documentclass") and re.search(
                r"\b(?:fontspec|xeCJK|ctex|ctexart|ctexrep|ctexbook)\b", arg):
            return "xelatex"
    return None


def classify(files):
    """Split by actual revision labels; filesystem time is not revision evidence."""
    revised = [f for f in files
               if any(h in os.path.basename(f).lower() for h in REVISED_HINTS)]
    original = [f for f in files
                if any(h in os.path.basename(f).lower() for h in ORIGINAL_HINTS)]
    if len(revised) == len(original) == 1 and revised[0] != original[0]:
        return original[0], revised[0]
    return None, None


def related_files(main_path, root):
    base_dir = os.path.dirname(main_path)
    bibs, support = [], []
    for directory in {base_dir, root}:
        if not directory or not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            full = os.path.join(directory, name)
            if not os.path.isfile(full):
                continue
            lower = name.lower()
            if lower.endswith(".bib"):
                bibs.append(full)
            elif lower.endswith((".cls", ".sty", ".bst")):
                support.append(full)
    return sorted(set(bibs)), sorted(set(support))


ASSET_COMMANDS = {"includegraphics", "includepdf", "lstinputlisting"}
ASSET_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg",
                    ".tif", ".tiff", ".ps", ".tex", ".lst", ".py", ".csv")


def check_assets(scans, main_path, root):
    """Resolve literal asset paths exactly where the staged build can see them."""
    findings = []
    main_dir = Path(main_path).parent
    search_dirs = [main_dir]
    for cmd in scans[0]["commands"]:
        if cmd["name"] == "graphicspath":
            for raw in re.findall(r"\{([^{}]+)\}", cmd.get("arg") or ""):
                if raw and "\\" not in raw:
                    search_dirs.append(main_dir / raw)
    for scan in scans:
        for cmd in scan["commands"]:
            if cmd["name"] not in ASSET_COMMANDS:
                continue
            raw = (cmd.get("arg") or "").strip()
            if not raw:
                continue
            rep = texcheck.Report(scan["source"])
            if "\\" in raw or "#" in raw:
                rep.add("ASSET_UNRESOLVED", texcheck.WARN, offset=cmd["offset"],
                        message="资源路径 %s 含宏或参数，静态分析无法确定目标" % raw,
                        root_cause="路径要在 TeX 展开后才能确定，文件名本身不是字面路径",
                        fix="结合真实构建日志和 .fls 核对实际读取的文件",
                        evidence="保留原路径，不猜测宏展开结果")
                findings.extend(rep.items)
                continue
            candidate_name = raw.strip("{}")
            candidate = Path(candidate_name)
            folders = [Path(scan["source"].path).parent, *search_dirs]
            candidates = []
            for folder in folders:
                path = candidate if candidate.is_absolute() else folder / candidate
                candidates.append(path)
                if not path.suffix:
                    candidates.extend(Path(str(path) + ext) for ext in ASSET_EXTENSIONS)
            resolved = next((p for p in candidates if project.in_dir(p, root)
                             and p.is_file() and not project.linked(p)), None)
            if resolved is None:
                outside = candidate.is_absolute() or not any(
                    project.in_dir(p, root) for p in candidates[:1])
                rep.add("ASSET_NOT_FOUND", texcheck.ERROR, offset=cmd["offset"],
                        message="\\%s 指向的资源不存在或不在可交付工程内：%s"
                                % (cmd["name"], raw),
                        root_cause=("绝对路径或工程外路径不会随源码一起交付" if outside else
                                    "主文件目录、子文件目录及 \\graphicspath 中均无此文件"),
                        fix="把资源放回工程相对路径并同步修改引用；不要虚构替代图件",
                        evidence="按字面路径及常见扩展名解析，已检查 %d 个候选位置"
                                 % len(candidates))
                findings.extend(rep.items)
    return findings


def execution_ignores(scan):
    """Regions where an include command is text/definition, not an execution."""
    text = scan["source"].text
    spans = [(row["start"], row["end"]) for key in ("comments", "verbatim")
             for row in scan[key]]
    masked = list(text)
    for start, end in spans:
        for i in range(start, min(end, len(masked))):
            if masked[i] != "\n":
                masked[i] = " "
    plain = "".join(masked)
    stack, inactive_start = [], None
    for match in re.finditer(r"\\(iffalse|if[A-Za-z@]+|fi)\b", plain):
        token = match.group(1)
        if token == "iffalse" and not stack:
            inactive_start = match.start()
            stack.append(token)
        elif token.startswith("if") and stack:
            stack.append(token)
        elif token == "fi" and stack:
            stack.pop()
            if not stack and inactive_start is not None:
                spans.append((inactive_start, match.end()))
                inactive_start = None
    definition = re.compile(
        r"\\(?:newcommand|renewcommand|providecommand|NewDocumentCommand|RenewDocumentCommand)\*?"
        r"\s*(?:\{\s*\\[A-Za-z@]+\s*\}|\\[A-Za-z@]+)\s*(?:\[[^\]]*\]\s*){0,2}")
    for match in definition.finditer(plain):
        start = match.end()
        if start >= len(text) or text[start] != "{":
            continue
        depth, end = 0, start
        while end < len(text):
            if text[end] == "\\":
                end += 2
                continue
            if text[end] == "{":
                depth += 1
            elif text[end] == "}":
                depth -= 1
                if depth == 0:
                    spans.append((match.start(), end + 1))
                    break
            end += 1
    return spans


def resolve_includes(main_path, root=None, limit=60):
    """Files pulled in with \\input / \\include, transitively.

    Half of a real manuscript lives in these, so a checker that only reads the
    main file would miss most of the braces, most of the tables and every
    label in the chapters. The walk is breadth-first with a visited set, so a
    pair of files that \\input each other cannot hang it.

    Returns (found_paths, missing) where `missing` records every \\input whose
    target does not exist: LaTeX treats that as a hard error
    ("File `x.tex' not found"), and silently ignoring it would make a broken
    manuscript look clean.
    """
    import re
    seen = {os.path.abspath(main_path)}
    order, queue, missing = [], [os.path.abspath(main_path)], []
    root = root or os.path.dirname(main_path)
    pattern = re.compile(r"\\(input|include|subfile)(?![A-Za-z])\s*(?:\{([^}]+)\}|([^\s%{}]+))")
    main_scan = texscan.scan_file(main_path)
    only_cmd = next((c for c in main_scan["commands"] if c["name"] == "includeonly"), None)
    include_only = ({x.strip().removesuffix(".tex") for x in (only_cmd.get("arg") or "").split(",") if x.strip()}
                    if only_cmd else None)
    while queue and len(order) < limit:
        path = queue.pop(0)
        try:
            text, _enc = texscan.read_text(path)
        except OSError:
            continue
        base = os.path.dirname(path)
        src_scan = texscan.scan_file(path)
        ignores = execution_ignores(src_scan)
        for match in pattern.finditer(text):
            if any(a <= match.start() < b for a,b in ignores):
                continue
            raw = (match.group(2) or match.group(3)).strip()
            if match.group(1) == "include" and include_only is not None \
                    and raw.removesuffix(".tex") not in include_only:
                continue
            if not raw:
                continue
            if "\\" in raw:
                missing.append({"raw": raw, "file": os.path.basename(path),
                                "line": text.count("\n", 0, match.start()) + 1,
                                "offset": match.start(), "source": path,
                                "dynamic": True})
                continue
            candidates = [os.path.join(folder, stem) for folder in (os.path.dirname(main_path), base)
                          for stem in (raw, raw + ".tex")]
            resolved = next((c for c in candidates if project.in_dir(c, root)
                             and os.path.isfile(c) and not project.linked(Path(c))), None)
            if resolved is None:
                missing.append({"raw": raw, "file": os.path.basename(path),
                                "line": text.count("\n", 0, match.start()) + 1,
                                "offset": match.start(), "source": path})
                continue
            resolved = os.path.abspath(resolved)
            if resolved in seen:
                continue
            seen.add(resolved)
            order.append(resolved)
            queue.append(resolved)
    if queue:
        missing.append({"raw": "include graph limit", "file": os.path.basename(main_path),
                        "line": 1, "offset": 0, "source": os.path.abspath(main_path),
                        "limit": True})
    return order, missing


def merged_scan(main_path, root, limit=80):
    """Expand literal includes at their positions for counter simulation only."""
    pattern = re.compile(r"\\(input|include|subfile)(?![A-Za-z])\s*(?:\{([^}]+)\}|([^\s%{}]+))")
    main_scan = texscan.scan_file(main_path)
    only_cmd = next((c for c in main_scan["commands"] if c["name"] == "includeonly"), None)
    include_only = ({x.strip().removesuffix(".tex") for x in (only_cmd.get("arg") or "").split(",") if x.strip()}
                    if only_cmd else None)
    expanded_count = [0]

    def expand(path, stack):
        text, _enc = texscan.read_text(path)
        if expanded_count[0] >= limit:
            return text
        src_scan = texscan.scan_file(path)
        ignores = execution_ignores(src_scan)
        pieces, cursor = [], 0
        for match in pattern.finditer(text):
            if any(a <= match.start() < b for a, b in ignores):
                continue
            raw = (match.group(2) or match.group(3)).strip()
            if match.group(1) == "include" and include_only is not None \
                    and raw.removesuffix(".tex") not in include_only:
                continue
            if not raw or "\\" in raw:
                continue
            candidates = [os.path.join(folder, stem)
                          for folder in (os.path.dirname(main_path), os.path.dirname(path))
                          for stem in (raw, raw + ".tex")]
            resolved = next((os.path.abspath(c) for c in candidates
                             if project.in_dir(c, root) and os.path.isfile(c)
                             and not project.linked(Path(c))), None)
            if resolved is None or resolved in stack or expanded_count[0] >= limit:
                continue
            pieces.append(text[cursor:match.start()])
            expanded_count[0] += 1
            pieces.append("\n" + expand(resolved, stack | {resolved}) + "\n")
            cursor = match.end()
        pieces.append(text[cursor:])
        return "".join(pieces)

    combined = expand(os.path.abspath(main_path), {os.path.abspath(main_path)})
    return texscan.scan_source(texscan.Source(main_path, combined))


def _early_failure(out_dir, reason, code):
    """Persist an honest result.json before an unusable invocation returns.

    A bare non-zero return with no artifact is read by standalone verifiers as
    an evaluation error. Keep the exit semantics, but always leave a
    contract-shaped record describing why nothing was produced.
    """
    result = {
        "case_id": "latex-case",
        "skill": {"name": NAME, "version": VERSION},
        "question": None,
        "status": "error", "status_reason": [reason],
        "inputs": {}, "build": {}, "checks": {}, "refs": {}, "diff": None,
        "findings": [{"code": code, "severity": "error", "file": None,
                      "line": None, "col": None, "snippet": "", "message": reason,
                      "root_cause": "入口参数或运行环境不可用",
                      "fix": "提供真实输入工程与独立输出目录后重跑",
                      "evidence": "入口级前置校验"}],
        "artifacts": ["result.json"], "project": {}, "repro": {"verified": False},
        "uncertainty": [{"kind": "input_unusable", "note": reason}],
        "sources": [],
        "change_log": [{"action": "aborted", "note": "未声称完成修改或编译"}],
    }
    try:
        _write_final_result(out_dir, result, {}, {})
    except Exception as exc:
        sys.stderr.write("fallback result.json could not be written: %s: %s\n"
                         % (type(exc).__name__, exc))
    return result


def run(input_dir, out_dir, engine_name=None, required=(), max_runs=4, *, main_name=None,
        original_name=None, revised_name=None, case_file=None, overrides=None, bundle=None,
        static_only=False, build_budget=600, baseline_dir=None, repair_enabled=True,
        include_review=False, verify_repair=True, allow_static_success=False,
        repair_project="repaired"):
    # Normalise to canonical real paths. os.walk / Path.resolve() may yield a
    # long path while the caller supplied a Windows 8.3 short path (or a
    # symlink); every later Path.relative_to(input_dir) would then raise
    # ValueError mid-run. Canonicalising once here keeps all of them valid.
    input_dir = os.path.realpath(os.path.abspath(input_dir))
    out_dir = os.path.realpath(os.path.abspath(out_dir))
    if not os.path.isdir(input_dir):
        sys.stderr.write("input directory does not exist: %s\n" % input_dir)
        _early_failure(out_dir, "input directory does not exist: %s" % input_dir,
                       "INPUT_MISSING")
        return 2
    if os.path.exists(out_dir) and not os.path.isdir(out_dir):
        # Writing "into" a regular file raises IsADirectoryError deep inside
        # io.open, which surfaces as a traceback rather than a message.
        sys.stderr.write("output path exists and is not a directory: %s\n"
                         % out_dir)
        return 2
    if project.in_dir(out_dir, input_dir):
        sys.stderr.write("output directory must be outside the input project\n")
        return 2
    case_path = Path(case_file or os.path.join(input_dir, "case.json"))
    case = _read_json(case_path)
    case = case if isinstance(case, dict) else {}
    case_id = case.get("case_id", case.get("id", "latex-case"))
    evidence_sources = []
    for evidence_path in (case_path, Path(input_dir) / "task.md"):
        if not evidence_path.is_file() or project.linked(evidence_path):
            continue
        try:
            shown = evidence_path.resolve().relative_to(Path(input_dir).resolve()).as_posix()
        except ValueError:
            shown = evidence_path.resolve().as_posix()
        evidence_sources.append({"path": shown, "sha256": project.digest(evidence_path)})
    result = {
        "case_id": case_id,
        "skill": {"name": NAME, "version": VERSION},
        "question": case.get("question") or case.get("task"),
        "status": "error",
        "status_reason": [],
        "inputs": {},
        "build": {},
        "checks": {},
        "refs": {},
        "diff": None,
        "findings": [],
        "artifacts": [],
        "repro": {},
        "uncertainty": [],
        "sources": evidence_sources,
        "change_log": [],
    }

    def fail(reason):
        result["status_reason"] = [reason]
        result["uncertainty"].append({"kind": "input_unusable", "note": reason})
        result["artifacts"] = ["result.json"]
        _write_final_result(out_dir, result, case, overrides or {})
        return 2

    baseline_path = Path(baseline_dir).resolve() if baseline_dir else None
    if baseline_path and not baseline_path.is_dir():
        return fail("原始工程目录不存在：%s" % baseline_path)
    if baseline_path and baseline_path == Path(input_dir).resolve():
        return fail("--baseline 必须指向不同于工作稿的原始工程")
    if baseline_path and project.in_dir(out_dir, baseline_path):
        return fail("输出目录不得位于 --baseline 原工程内，否则会污染变更证据")

    if case_file or case_path.exists():
        try:
            supplied_case = json.loads(case_path.read_text(encoding="utf-8-sig"))
            if not isinstance(supplied_case, dict):
                return fail("case.json 必须是 JSON 对象")
        except (OSError, ValueError) as exc:
            return fail("无法读取原始 case.json: " + str(exc))

    tex_files = find_tex(input_dir, case)
    if not tex_files:
        return fail("输入目录中没有 .tex 文件")

    main_path, all_mains = pick_main(tex_files)
    if main_path is None:
        return fail("%d 个 .tex 文件中没有找到 \\documentclass，无法确定主文件" % len(tex_files))
    original, revised = classify(all_mains)
    try:
        original_hint = original_name or case.get("original_tex")
        revised_hint = revised_name or case.get("revised_tex")
        main_hint = main_name or case.get("main_tex") or case.get("main_file")
        if original_hint:
            original = str(project.pin(input_dir, original_hint))
        if revised_hint:
            revised = str(project.pin(input_dir, revised_hint))
        if main_hint:
            main_path = str(project.pin(input_dir, main_hint))
        elif revised:
            main_path = revised
        elif len(all_mains) > 1:
            return fail("多个独立主文件，无法可靠选择；请按实际任务用 --main 指定")
        if main_path not in all_mains:
            return fail("所选主文件没有可识别的 \\documentclass")
        required_case = case.get("required_fields")
        if not required and isinstance(required_case, list) and all(isinstance(x, str) for x in required_case):
            required = required_case
        staged = project.stage(input_dir, main_path, out_dir)
        tree_changes, tree_patch = (project.compare_trees(input_dir, baseline_path)
                                    if baseline_path else ([], ""))
        baseline_main = (baseline_path / Path(main_path).relative_to(input_dir)
                         if baseline_path else None)
    except (OSError, ValueError, TypeError) as exc:
        return fail(str(exc))

    scan = texscan.scan_file(main_path)
    included, missing_includes = resolve_includes(main_path, input_dir)
    include_scans = [texscan.scan_file(path) for path in included]
    all_scans = [scan, *include_scans]
    active_bibs = set()
    unresolved_bibs = []
    _, support = related_files(main_path, input_dir)
    for item in all_scans:
        source = item["source"]
        for cmd in item["commands"]:
            if cmd["name"] not in {"bibliography", "addbibresource"}:
                continue
            for raw in (cmd.get("arg") or "").split(","):
                raw = raw.strip()
                if not raw:
                    continue
                name = raw if raw.lower().endswith(".bib") else raw + ".bib"
                path = Path(main_path).parent / name
                if not any(c in name for c in "\\{}#") and project.in_dir(path, input_dir) and path.is_file() and not project.linked(path):
                    active_bibs.add(str(path.resolve()))
                else:
                    unresolved_bibs.append((source, cmd, raw))
    bib_files = sorted(active_bibs)
    bib_texts = {path: texscan.read_text(path)[0] for path in bib_files}

    needed_in_main = [field for field in required if not any(texcheck._has_field(sub, field) for sub in include_scans)]
    findings, stats = texcheck.run(scan, needed_in_main)
    findings.extend(check_assets(all_scans, main_path, input_dir))
    any_bib = any(any(c["name"] in {"bibliography", "printbibliography", "bibitem"}
                     for c in item["commands"]) or texcheck._has_env(item, "thebibliography") for item in all_scans)
    any_cite = any(any(c["name"] in texrefs.CITE_CMDS for c in item["commands"]) for item in all_scans)
    findings = [f for f in findings if not
                (f["code"] == "BIBLIOGRAPHY_WITHOUT_CITE" and any_cite or
                 f["code"] == "CITE_WITHOUT_BIBLIOGRAPHY" and any_bib)]
    labels_seen, extra_labels = {}, {}
    for index, item in enumerate(all_scans):
        source = item["source"]
        if index:
            sub_findings, _sub_stats = texcheck.run(item, fragment=True, packages=texcheck.loaded_packages(scan))
            findings.extend(sub_findings)
            extra_labels.update({k: v for k, v in texrefs.collect_labels(item).items() if k not in extra_labels})
        for cmd in item["commands"]:
            key = (cmd.get("arg") or "").strip()
            if cmd["name"] != "label" or not key:
                continue
            prior = labels_seen.get(key)
            if prior and (index or prior[0] != source.path):
                rep = texcheck.Report(source)
                rep.add("DUPLICATE_LABEL", texcheck.ERROR, offset=cmd["offset"],
                        message=f"标签 {key} 重复（首次：{Path(prior[0]).relative_to(input_dir).as_posix()}:{prior[1]}）",
                        root_cause="跨文件重复标签会改变交叉引用的指向",
                        fix="将标签改为唯一键并同步相关引用", key=key)
                findings.extend(rep.items)
            labels_seen.setdefault(key, (source.path, cmd["line"]))
    for source, cmd, raw in unresolved_bibs:
        rep = texcheck.Report(source)
        rep.add("BIB_RESOURCE_UNRESOLVED", texcheck.WARN, offset=cmd["offset"],
                message=f"无法从主文件目录解析书目资源 {raw}",
                root_cause="字面路径不存在、超出工程根目录，或由宏在编译时展开",
                fix="核对真实资源和构建日志；保留原模板路径")
        findings.extend(rep.items)

    for miss in missing_includes:
        report = texcheck.Report(scan["source"]) if miss["source"] == main_path \
            else texcheck.Report(next((s["source"] for s in include_scans
                                       if s["source"].path == miss["source"]),
                                      scan["source"]))
        if miss.get("dynamic") or miss.get("limit"):
            report.add("INPUT_UNRESOLVED", texcheck.WARN, offset=miss["offset"],
                       message=("包含图超过扫描上限，剩余输入未展开" if miss.get("limit") else
                                "动态包含路径未展开：%s" % miss["raw"]),
                       root_cause="目标要在 TeX 展开后确定，静态扫描不能证明其存在或编号",
                       fix="结合真实日志和 .fls 核对；必要时用 --main 和明确相对路径重跑",
                       evidence="本次静态标签与编号映射不覆盖上述未展开部分")
        else:
            report.add("INPUT_NOT_FOUND", texcheck.ERROR, offset=miss["offset"],
                       message="\\input{%s} 指向的文件不存在" % miss["raw"],
                       root_cause="TeX 报 File `%s.tex' not found 并中断编译；"
                                  "多半是重命名或移动文件后忘了改主文件" % miss["raw"],
                       fix="把文件放回该路径，或把 \\input 的参数改成实际文件名",
                       evidence="在 %s 中引用，同目录下找不到 %s 或 %s.tex"
                                % (miss["file"], miss["raw"], miss["raw"]))
        findings.extend(report.items)

    ref_findings, ref_data = texrefs.resolve(scan, bib_files, bib_texts,
                                             os.path.dirname(main_path),
                                             extra_labels=extra_labels, include_scans=include_scans)
    # Counter arithmetic must see children at their exact inclusion positions.
    # Only derived counters/numbers are taken from the synthetic scan; all
    # evidence locations continue to come from the original per-file scans.
    combined = merged_scan(main_path, input_dir)
    _combined_findings, combined_data = texrefs.resolve(
        combined, bib_files, bib_texts, os.path.dirname(main_path))
    label_locations, label_sources = {}, {}
    for item in all_scans:
        for key, value in texrefs.collect_labels(item).items():
            label_locations.setdefault(key, value)
            label_sources.setdefault(key, item)
    numbered_labels = []
    for combined_label in combined_data["labels"]:
        key = combined_label["key"]
        location = label_locations.get(key, combined_label)
        numbered_labels.append({**combined_label, **location,
                                "number": combined_label.get("number"),
                                "kind": combined_label.get("kind")})
    reported_duplicate_keys = {f.get("key") for f in findings + ref_findings
                               if f.get("code") == "DUPLICATE_LABEL"}
    for combined_label in combined_data["labels"]:
        key = combined_label["key"]
        if not combined_label.get("duplicate_at") or key in reported_duplicate_keys:
            continue
        source = label_sources[key]
        location = label_locations[key]
        report = texcheck.Report(source["source"])
        report.add("DUPLICATE_LABEL", texcheck.ERROR, line=location["line"],
                   message="标签 %s 在展开的输入序列中重复定义" % key,
                   root_cause="同一子文件被重复 \\input/\\include，或标签在展开后重复",
                   fix="删除重复包含或为每次实例使用唯一标签",
                   evidence="按实际包含位置展开后发现 multiply-defined label", key=key)
        findings.extend(report.items)
        reported_duplicate_keys.add(key)
    ref_data["labels"] = numbered_labels
    ref_data["counters"] = combined_data["counters"]
    ref_data["issued_numbers"] = combined_data.get("issued_numbers") or {}
    all_refs = list(ref_data["refs"])
    for sub in include_scans:
        for cmd in sub["commands"]:
            if cmd["name"] in texrefs.REF_CMDS:
                for key in texrefs.command_ref_keys(cmd):
                    all_refs.append({"key": key, "cmd": cmd["name"],
                                     "file": sub["source"].name, "line": cmd["line"],
                                     "offset": cmd["offset"], "source_path": sub["source"].path,
                                     "wants": texrefs.REF_CMDS[cmd["name"]]})
    ref_data["refs"] = all_refs
    findings.extend(f for f in ref_findings
                    if f["code"] not in {"HARDCODED_REF_STALE", "UNUSED_LABEL"})

    all_labels = {l["key"]: l for l in ref_data["labels"]}
    for sub in include_scans:
        report = texcheck.Report(sub["source"])
        for miss in texrefs.unresolved_refs(sub, all_labels):
            report.add("UNDEFINED_REF", texcheck.ERROR, offset=miss["offset"],
                       message="\\%s{%s} 没有对应的 \\label（子文件 %s）"
                               % (miss["cmd"], miss["key"], sub["source"].name),
                       root_cause="成品里印出 ??；编译能通过，容易被漏掉",
                       fix="确认 \\label{%s} 是否存在或拼错" % miss["key"],
                       evidence="全文（含 %d 个子文件）共 %d 个标签"
                                % (len(included), len(all_labels)), key=miss["key"])
        for ref in (r for r in all_refs if r.get("source_path") == sub["source"].path):
            target = all_labels.get(ref["key"])
            if target and ref["wants"] != "any" and target["kind"] != ref["wants"]:
                report.add("REF_KIND_MISMATCH", texcheck.WARN, offset=ref["offset"],
                           message="\\%s{%s} 指向的是%s（编号 %s），不是公式"
                                   % (ref["cmd"], ref["key"],
                                      texrefs._kind_cn(target["kind"]), target["number"]),
                           root_cause="\\eqref 强制公式语义，目标标签却属于图、表或章节",
                           fix="改用 \\ref，或把 \\label 移到目标公式内",
                           evidence="跨文件标签编号已按 \\input 出现位置推演", key=ref["key"])
        findings.extend(report.items)

    hardcoded = []
    for item in all_scans:
        report = texcheck.Report(item["source"])
        for row in texrefs._hardcoded_refs(item, combined_data["counters"],
                                           combined_data.get("issued_numbers")):
            row["file"] = item["source"].name
            row["source_path"] = item["source"].path
            hardcoded.append(row)
            tail = ("但全文只有 %d 个%s" % (row["max"], texrefs._kind_cn(row["kind"]))
                    if row["max"] else "但全文没有任何%s" % texrefs._kind_cn(row["kind"]))
            report.add("HARDCODED_REF_STALE", texcheck.WARN, offset=row["offset"],
                       message="正文手写“%s %s”，%s" % (row["prefix"], row["number"], tail),
                       root_cause="手写编号不随全文增删和 \\input 顺序变化",
                       fix="改用 \\ref{...}；若引用外部作品，写明出处",
                       evidence="按全文实际输入顺序推演，最大编号 %s" % (row["max"] or "无"))
        findings.extend(report.items)
    ref_data["hardcoded"] = hardcoded

    used_keys = {row["key"] for row in all_refs}
    unused = [row["key"] for row in numbered_labels if row["key"] not in used_keys]
    if unused:
        first_key = unused[0]
        first = label_locations[first_key]
        report = texcheck.Report(label_sources[first_key]["source"])
        report.add("UNUSED_LABEL", texcheck.NOTE, line=first["line"],
                   message="%d 个标签定义了但全文没有引用：%s"
                           % (len(unused), "、".join(unused[:6]) + ("…" if len(unused) > 6 else "")),
                   root_cause="不是编译错误；可能是改稿遗留的孤立标签",
                   fix="确认是否漏引；不需要时删除标签",
                   evidence="主文件及子文件 \\ref 共 %d 处" % len(all_refs), keys=unused)
        findings.extend(report.items)
    ref_data["stats"].update({
        "labels": len(numbered_labels), "external_labels": 0, "refs": len(all_refs),
        "undefined_refs": sum(1 for row in all_refs if row["key"] not in all_labels),
        "hardcoded": len(hardcoded),
    })

    desired = engine_name or case.get("engine") or engine_from_source(scan)
    if isinstance(desired, str) and desired not in texbuild.ENGINES:
        lowered = desired.lower()
        desired = next((name for name in texbuild.ENGINES
                        if re.search(r"(?<![a-z])%s(?![a-z])" % name, lowered)), desired)
    engines = [] if static_only else texbuild.detect_engines(desired) if isinstance(desired, str) or desired is None else []
    if not engines and not static_only and desired == "xelatex" and not (engine_name or case.get("engine")):
        engines = texbuild.detect_engines("tectonic")
    chosen = engines[0] if engines else None

    if chosen:
        build = texbuild.run_live(Path(out_dir) / staged["main"], chosen, out_dir,
                                 max_runs=max_runs, bundle=bundle, budget=build_budget)
        build["planned"] = texbuild.plan_rounds(scan, ref_data)
        parsed = build.get("parsed") or {}
        for err in parsed.get("errors", []):
            findings.append({
                "code": "COMPILE_ERROR",
                "severity": texcheck.ERROR,
                "file": err.get("file"),
                "line": err.get("line"),
                "col": None,
                "snippet": (err.get("context") or "")[:90],
                "message": err.get("message", ""),
                "root_cause": err.get("root_cause", ""),
                "fix": err.get("fix", ""),
                "evidence": err.get("evidence") or "编译日志原样提取",
            })
        for warn in parsed.get("warnings", []):
            findings.append({
                "code": "COMPILE_WARNING",
                "severity": texcheck.WARN,
                "file": warn.get("file") or scan["source"].name,
                "line": warn.get("line"),
                "col": None,
                "snippet": "",
                "message": warn.get("message", ""),
                "root_cause": warn.get("root_cause", ""),
                "fix": warn.get("fix", ""),
                "evidence": "编译日志原样提取",
            })
        overfull = parsed.get("overfull", [])
        for item in overfull[:20]:
            findings.append({
                "code": "OVERFULL_BOX",
                "severity": texcheck.WARN,
                "file": scan["source"].name,
                "line": item.get("line_from"),
                "col": None,
                "snippet": "",
                "message": "%s：超出 %.1f pt%s"
                           % (item["kind"], item["pt"],
                              "，行 %s--%s" % (item["line_from"],
                                               item["line_to"])
                              if item.get("line_to") else ""),
                "root_cause": "该行超出页宽或过疏；成品会出现黑框或字距异常",
                "fix": "按对象处理：正文调整断行；图片按版心设置宽度；表格改用 p{...}/tabularx 列或 longtable，禁止整体缩放掩盖溢出",
                "evidence": "编译日志 Overfull/Underfull 行",
            })
        pdf_validation = build.get("pdf_validation") or {}
        if pdf_validation and not pdf_validation.get("valid"):
            findings.append({
                "code": "INVALID_PDF", "severity": texcheck.ERROR,
                "file": scan["source"].name, "line": None, "col": None, "snippet": "",
                "message": "本轮没有通过有效性检查的 PDF",
                "root_cause": pdf_validation.get("error") or "PDF 缺失或结构不完整",
                "fix": "根据逐轮日志修复编译；不得交付旧 PDF 或只有文件头的截断文件",
                "evidence": "PDF 检查：" + ", ".join(pdf_validation.get("checks") or ["missing_file"]),
            })
    else:
        build = texbuild.run_static(scan, ref_data)
        findings.append({
            "code": "NO_TEX_ENGINE",
            "severity": texcheck.NOTE,
            "file": scan["source"].name,
            "line": None,
            "col": None,
            "snippet": "",
            "message": "未启用或未检测到所需的 TeX 引擎，本次为静态检查",
            "root_cause": "静态检查能覆盖源码层面的绝大多数编译失败原因，"
                          "但无法确认宏包/字体版本，也无法给出产物哈希",
            "fix": "安装 TeX Live（或 MiKTeX）后重跑，即可得到真实 .log 与 .pdf",
            "evidence": "PATH 中未找到 %s"
                        % "/".join(texbuild.ENGINES),
        })

    diff_findings, diff_summary = [], None
    compare_original, compare_revised = original, revised
    baseline_mode = bool(baseline_main and baseline_main.is_file())
    if baseline_mode:
        compare_original, compare_revised = str(baseline_main), main_path
    if compare_original and compare_revised and compare_original != compare_revised:
        old_scan = texscan.scan_file(compare_original)
        new_scan = (scan if os.path.abspath(compare_revised)
                    == os.path.abspath(main_path) else texscan.scan_file(compare_revised))
        diff_findings, diff_summary = texdiff.compare(old_scan, new_scan)
        diff_summary["original"] = ("original/" + Path(main_path).relative_to(input_dir).as_posix()
                                    if baseline_mode else os.path.basename(compare_original))
        diff_summary["revised"] = (Path(main_path).relative_to(input_dir).as_posix()
                                   if baseline_mode else os.path.basename(compare_revised))
        patch = tree_patch if baseline_mode else project.diff(compare_original, compare_revised, Path(input_dir))
        texrep.write(os.path.join(out_dir, "changes.diff"), patch)
        findings = findings + diff_findings
    elif baseline_path:
        texrep.write(os.path.join(out_dir, "changes.diff"), tree_patch)

    # ---- repair stage --------------------------------------------------
    # Only deterministic, provable syntax fixes are applied, and only to a
    # copy inside out_dir. The input tree is never touched, so a reviewer can
    # diff the two trees and reject the whole stage if they disagree with it.
    repair_result = None
    # A repair directory that collides with the staged copy would overwrite the
    # untouched evidence; one with a separator or ".." would write outside the
    # run. Both fall back to the default name instead of failing the whole run.
    safe_name = os.path.basename(repair_project or "")
    if (not safe_name or safe_name in (".", "..") or safe_name != repair_project
            or safe_name == staged["root"]):
        repair_project = "repaired"
    if repair_enabled:
        repair_result = _repair_stage(findings, input_dir, out_dir, repair_project,
                                      include_review=include_review,
                                      verify=verify_repair,
                                      engine=(build.get("engine") or {}).get("name"),
                                      budget=max(30, min(build_budget // 3, 120)),
                                      sources=[row["input"] for row in staged["inputs"]])
        if repair_result and repair_result["patch"].strip():
            _append_patch(os.path.join(out_dir, "changes.diff"),
                          repair_result["patch"], repair_project)

    build_paths = {}
    for k in ("pdf_path", "log_path", "recorder_path", "dependency_path", "preview_path"):
        if build.get(k):
            build_paths[k] = Path(build[k]).relative_to(out_dir).as_posix()
    pass_logs = [Path(path).relative_to(out_dir).as_posix()
                 for path in build.get("pass_logs") or [] if Path(path).is_file()]
    staged_unchanged = project.verify_staged(out_dir, staged["inputs"])
    if not staged_unchanged:
        build_paths.pop("pdf_path", None)
    artifact_list = ["result.json", "diagnostics.json", "diagnostics.md",
                     "label_map.json", "reproduce.md", "reproduce.json"]
    artifact_list.extend(row["path"] for row in staged["inputs"])
    artifact_list.extend(build_paths.values())
    artifact_list.extend(pass_logs)
    if repair_result is not None:
        artifact_list.extend(["repair_plan.json", "repair.md"])
        artifact_list.extend(repair_result["files"])
    if diff_summary is not None or baseline_path or (
            repair_result and repair_result["patch"].strip()):
        artifact_list.append("changes.diff")
    manifest, markdown = texrep.build_manifest(
        scan, ref_data, build,
        sources=[main_path] + included + support, out_dir=build.get("work_dir") or out_dir,
        bib_files=bib_files)
    manifest["project"] = staged
    manifest["output_relative_paths"] = build_paths
    manifest["observed_runs"] = build.get("runs", [])
    manifest["source_bytes_preserved"] = staged_unchanged
    manifest["toolchain_log_reproducibility"] = (
        "one observed build; independent repeat and PDF equality not checked by this run")
    manifest["verified"] = manifest["verified"] and staged_unchanged
    if build.get("recorder_path"):
        inp = Path(build["recorder_path"]).read_text(encoding="utf-8", errors="replace").splitlines()
        manifest["recorder_inputs"] = sorted(set(x[6:] for x in inp if x.startswith("INPUT ")))
    texrep.write(os.path.join(out_dir, "reproduce.md"), markdown)
    _write(out_dir, "reproduce.json", manifest)

    source_by_name = {}
    for item in all_scans:
        name, path = item["source"].name, item["source"].path
        source_by_name[name] = None if name in source_by_name else path
    for finding in findings:
        absolute = finding.pop("_source_abs", None) or source_by_name.get(finding.get("file"))
        if absolute and project.in_dir(absolute, input_dir):
            finding["file"] = Path(absolute).relative_to(input_dir).as_posix()
        elif finding.get("file"):
            finding["file"] = Path(str(finding["file"])).as_posix()
    for collection in ("labels", "refs", "cites", "hardcoded"):
        for row in ref_data.get(collection) or []:
            absolute = row.get("source_path") or source_by_name.get(row.get("file"))
            if absolute and project.in_dir(absolute, input_dir):
                relative = Path(absolute).relative_to(input_dir).as_posix()
                row["file"] = relative
                if "source_path" in row:
                    row["source_path"] = absolute

    order = {texcheck.ERROR: 0, texcheck.WARN: 1, texcheck.NOTE: 2}
    findings.sort(key=lambda f: (order.get(f["severity"], 3),
                                 f.get("line") or 0, f["code"]))

    errors = sum(1 for f in findings if f["severity"] == texcheck.ERROR)
    warns = sum(1 for f in findings if f["severity"] == texcheck.WARN)
    notes = sum(1 for f in findings if f["severity"] == texcheck.NOTE)

    # Verification ladder: the status names what was demonstrated, not what was
    # attempted. Rung 4 needs a validated PDF; rung 3 needs a delivered repair
    # that re-checks clean; rung 2 is honest static cleanliness; rung 1 is the
    # presence of problems that survive everything this run could do.
    repaired_clean = bool(repair_result and repair_result["counts"]["applied"]
                          and repair_result["verification"] and
                          repair_result["verification"].get("clean"))
    compiled = bool(build.get("engine") and build.get("converged")
                    and "pdf_path" in build_paths)
    if compiled:
        level, status = 4, "success"
    elif repaired_clean:
        level, status = 3, "success"
    elif errors:
        level, status = 1, "partial"
    else:
        level = 2
        status = "success" if allow_static_success else "partial"

    reasons = []
    if level == 4:
        reasons.append("真实编译 %d 轮后收敛，PDF 通过有效性检查"
                       % len(build.get("runs") or []))
    elif level == 3:
        ver = repair_result["verification"]
        reasons.append("交付修复工程 %s/：应用 %d 处确定性修复，复检 %d error / %d warn"
                       % (repair_project, repair_result["counts"]["applied"],
                          ver.get("errors", 0), ver.get("warns", 0)))
        if errors:
            reasons.append("输入原有 %d 处 error，均已在交付工程中消除" % errors)
        if not build.get("engine"):
            reasons.append("本机无 TeX 引擎，未产出 PDF；该限制记在 uncertainty，"
                           "不代表源码仍有问题")
    elif level == 1:
        reasons.append("检出 %d 处会导致编译失败或成品错误的问题" % errors)
        if repair_result and repair_result["counts"]["applied"]:
            left = repair_result["verification"].get("errors") if repair_result["verification"] else None
            reasons.append("已确定性修复 %d 处，复检仍有 %s 处 error 需作者判断"
                           % (repair_result["counts"]["applied"],
                              left if left is not None else "若干"))
    else:
        reasons.append("源码静态检查无阻断性问题（0 error / %d warn）" % warns)
        if build.get("engine"):
            reasons.append(build.get("error")
                           or "有引擎但没有可核实的收敛 PDF，或源码在编译时发生变化")
        else:
            reasons.append("未启用或找不到所需 TeX 引擎；仅作静态推演，未产出 PDF")
    if staged["skipped"]:
        status = "partial"
        reasons.append("有供复编参考的项目文件未能复制，见 project.skipped")
    if warns:
        reasons.append("输入另有 %d 处警告需人工判断" % warns)
    if repair_result and repair_result["counts"]["skipped"]:
        reasons.append("%d 处问题未自动改写（需作者意图或未找到唯一依据），"
                       "见 repair_plan.json" % repair_result["counts"]["skipped"])
    if diff_summary and diff_summary.get("unannotated"):
        reasons.append("改稿有 %d 处数值变动未注明原因，需作者确认"
                       % diff_summary["unannotated"])
    if not reasons:
        reasons = ["源码结构完整、引用全部解析，无阻断性问题"]

    result.update({
        "status": status,
        "status_reason": reasons,
        "inputs": {
            "main": Path(main_path).relative_to(input_dir).as_posix(),
            "tex_files": [Path(p).relative_to(input_dir).as_posix() for p in tex_files],
            "included": [Path(p).relative_to(input_dir).as_posix() for p in included],
            "bib": [Path(p).relative_to(input_dir).as_posix() for p in bib_files],
            "support": [Path(p).relative_to(input_dir).as_posix() for p in support],
            "original": (diff_summary["original"] if baseline_mode and diff_summary else
                         Path(original).relative_to(input_dir).as_posix() if original else None),
            "revised": (Path(main_path).relative_to(input_dir).as_posix() if baseline_mode else
                        Path(revised).relative_to(input_dir).as_posix() if revised else None),
        },
        "project": staged,
        "build": {
            "mode": build.get("mode"),
            "engine": (build.get("engine") or {}).get("name"),
            "engine_version": (build.get("engine") or {}).get("version"),
            "converged": build.get("converged"),
            "runs": len(build.get("runs") or []),
            "planned_runs": (build.get("planned") or {}).get("planned_runs"),
            "round_plan": (build.get("planned") or {}).get("steps", []),
            "would_add": build.get("would_add", []),
            "pdf": build_paths.get("pdf_path"),
            "log": build_paths.get("log_path"),
            "recorder": build_paths.get("recorder_path"),
            "dependency_rules": build_paths.get("dependency_path"),
            "preview": build_paths.get("preview_path"),
            "pass_logs": pass_logs,
            "pdf_validation": build.get("pdf_validation"),
            "visual_check": build.get("visual_check"),
            "budget_seconds": build.get("build_budget_seconds"),
            "error": build.get("error"),
        },
        "checks": {"errors": errors, "warns": warns, "notes": notes,
                   "stats": stats},
        "refs": {"stats": ref_data["stats"],
                 "counters": ref_data["counters"],
                 "cites": [{**row, "source_path": Path(row["source_path"]).relative_to(input_dir).as_posix()}
                           for row in ref_data["cites"]],
                 "bib_entries": ref_data["bib_entries"],
                 "bib_resources": [Path(path).relative_to(input_dir).as_posix() for path in bib_files],
                 "documentclass": ref_data["documentclass"]},
        "diff": diff_summary,
        "environment": _environment(out_dir, engines),
        "repair": _repair_summary(repair_result, repair_project, input_dir),
        "verification": {
            "level": level,
            "label": VERIFY_LABELS[level],
            "proved": VERIFY_PROVED[level],
        },
        "findings": findings,
        "artifacts": artifact_list,
        "repro": {"verified": manifest["verified"],
                  "evidence": manifest["evidence"],
                  "path": "reproduce.md",
                  "missing": [m["item"] for m in manifest["missing"]]},
        "uncertainty": _uncertainty(build, diff_summary, ref_data, included) +
                       ([{"kind": "unresolved_inputs",
                          "note": "有动态包含或超出扫描上限；其文件、引用与编号未纳入静态全文映射"}]
                        if any(m.get("dynamic") or m.get("limit") for m in missing_includes) else []),
        "sources": evidence_sources + [{"path": x["input"], "sha256": x["sha256"]} for x in staged["inputs"]],
        "change_log": [{"action": "staged_project", "path": staged["main"],
                        "note": "保留可编辑源码的字节及相对目录，没有自动改写科研事实"}] +
                      tree_changes +
                      ([{"action": "comparison", "path": "changes.diff",
                         "original": diff_summary["original"], "revised": diff_summary["revised"]}]
                       if diff_summary is not None else []) +
                      _repair_change_log(repair_result, repair_project),
    })
    if build.get("error"):
        result["uncertainty"].append({"kind": "compile_failure", "note": build["error"]})
    diagnostics = {
        "skill": {"name": NAME, "version": VERSION},
        "main": Path(main_path).relative_to(input_dir).as_posix(),
        "counts": {"errors": errors, "warns": warns, "notes": notes},
        "findings": findings,
    }
    _write(out_dir, "diagnostics.json", diagnostics)
    report_mod.write(out_dir, result, diagnostics)
    _write(out_dir, "label_map.json", {
        "counters": ref_data["counters"],
        "labels": ref_data["labels"],
        "refs": ref_data["refs"],
        "hardcoded": ref_data["hardcoded"],
    })
    _write_final_result(out_dir, result, case, overrides or {})

    sys.stdout.write(
        "harness: %s case=%s mode=%s errors=%d warns=%d labels=%d\n"
        % (result["status"], case_id, build.get("mode"), errors, warns,
           ref_data["stats"]["labels"]))
    return 0 if status in ("success", "partial") else 1


VERIFY_LABELS = {
    4: "compiled",
    3: "repaired-and-rechecked",
    2: "static-clean",
    1: "problems-remain",
}
VERIFY_PROVED = {
    4: "引擎真实编译并收敛，PDF 通过结构有效性检查",
    3: "已交付修复后的工程，且复检 0 error",
    2: "静态检查未发现阻断性问题；本次没有产出任何编译产物",
    1: "存在会阻断编译或污染成品的问题，本次未能全部消除",
}


def _append_patch(path, patch, project_name):
    """Write/append a repair patch without ever losing an existing diff."""
    header = ("# ---- deterministic repairs applied to %s/ ----\n"
              "# every hunk below was applied by a rule that can prove the edit;\n"
              "# numbers, symbols and claims were never rewritten\n" % project_name)
    try:
        with io.open(path, "a", encoding="utf-8", newline="") as fh:
            fh.write(("\n" if os.path.getsize(path) else "") + header + patch)
    except OSError:
        return False
    return True


def _tree_files(root, out_dir):
    rows = []
    for path in sorted(Path(root).rglob("*")):
        if path.is_file() and not project.linked(path):
            rows.append(Path(path).relative_to(out_dir).as_posix())
    return rows


def _repair_stage(findings, input_dir, out_dir, project_name, *, include_review=False,
                  verify=True, engine=None, budget=240, sources=None):
    """Plan, apply and re-check the deterministic repairs on a copy.

    The copy lives in `out_dir/<project_name>/`; the caller's tree is read-only
    evidence. A failure here degrades to "no repair offered" rather than
    destroying the diagnostics the rest of the run already produced.
    """
    empty = {"patch": "", "files": [], "plan": [], "project": project_name,
             "counts": {"planned": 0, "applied": 0, "skipped": 0,
                        "files_changed": 0},
             "verification": None, "error": None}
    dst = Path(out_dir) / project_name
    try:
        proposals = repair_mod.plan(findings, input_dir)
    except Exception as exc:                                    # pragma: no cover
        empty["error"] = "规划失败：%s: %s" % (type(exc).__name__, exc)
        return empty
    try:
        report = repair_mod.apply(proposals, input_dir, dst,
                                  include_review=include_review,
                                  sources=sources)
    except Exception as exc:                                    # pragma: no cover
        empty["error"] = "应用失败：%s: %s" % (type(exc).__name__, exc)
        return empty

    result = {
        "patch": report["patch"],
        "files": _tree_files(dst, out_dir),
        "plan": proposals,
        "project": project_name,
        "counts": report["counts"],
        "files_copied": report.get("files_copied"),
        "verification": None,
        "error": None,
    }

    if verify and report["counts"]["applied"]:
        result["verification"] = _recheck(dst, out_dir, engine=engine, budget=budget)

    payload = {
        "skill": {"name": NAME, "version": VERSION},
        "project": project_name,
        "input_root_files": len(_tree_files(input_dir, Path(input_dir))),
        "counts": report["counts"],
        "confidence_policy": {
            "safe": "可由规则证明的本地语法修复，自动应用",
            "review": "需要作者确认的补全（如补文献表），仅在 --include-review 时应用",
            "manual": "涉及作者意图（列数、环境配对、断行），从不自动改写",
        },
        "repairs": [{key: rep.get(key) for key in
                     ("id", "code", "confidence", "file", "line", "col", "kind",
                      "before", "after", "applied", "skip_reason", "rationale",
                      "evidence")}
                    for rep in proposals],
        "verification": result["verification"],
        "error": result["error"],
    }
    _write(out_dir, "repair_plan.json", payload)
    texrep.write(os.path.join(out_dir, "repair.md"),
                 _repair_markdown(payload, findings))
    return result


def _recheck(root, out_dir, engine=None, budget=240):
    """Re-run the whole pipeline on the repaired copy and read its own numbers.

    This is the only honest way to claim a repair worked: the same checks that
    found the problems are run again, on the delivered tree, by the same code.
    When an engine was available for the original run it is reused, because a
    repaired project that compiles is the strongest evidence there is.
    """
    tmp = tempfile.mkdtemp(prefix="latex-repair-recheck-")
    try:
        buffer = io.StringIO()
        stdout, sys.stdout = sys.stdout, buffer
        try:
            run(str(root), tmp, engine, (), 2, repair_enabled=False,
                allow_static_success=False, static_only=engine is None,
                build_budget=max(30, min(int(budget), 300)))
        finally:
            sys.stdout = stdout
        data = _read_json(os.path.join(tmp, "result.json"))
    except Exception as exc:                                    # pragma: no cover
        return {"mode": "static", "clean": False,
                "error": "%s: %s" % (type(exc).__name__, exc)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    counts = (data.get("checks") or {})
    errors = counts.get("errors")
    built = data.get("build") or {}
    return {
        "mode": built.get("mode") or ("live" if engine else "static"),
        "clean": errors == 0,
        "errors": errors,
        "warns": counts.get("warns"),
        "notes": counts.get("notes"),
        "engine": built.get("engine"),
        "pdf": built.get("pdf"),
        "status": data.get("status"),
        "remaining": sorted({row.get("code") for row in (data.get("findings") or [])
                             if row.get("severity") == "error"}),
    }


def _repair_display(rep):
    """One readable sentence per edit, because ``→`` is wrong for insertions."""
    kind = rep.get("kind")
    after = rep.get("after")
    after = after if isinstance(after, str) else " + ".join(after or [])
    if kind == "insert_line":
        return "新增行 `%s`" % after
    if kind == "insert_block":
        return "新增 %d 行：`%s`" % (len(rep.get("after") or []), after)
    if kind == "move_line":
        return "整行移到第 %d 行之前（内容不变）" % ((rep.get("at_line") or 0) + 1)
    return "`%s` → `%s`" % (rep.get("before"), after)


def _repair_markdown(payload, findings):
    counts = payload["counts"]
    lines = ["# 修复报告", "",
             "输入工程只读；所有改写都发生在 `%s/`，可用 `changes.diff` 逐行复核。"
             % payload["project"], "",
             "| 项 | 数量 |", "| --- | --- |",
             "| 规划 | %d |" % counts["planned"],
             "| 已应用 | %d |" % counts["applied"],
             "| 未应用 | %d |" % counts["skipped"],
             "| 改动文件 | %d |" % counts["files_changed"], ""]
    applied = [r for r in payload["repairs"] if r.get("applied")]
    if applied:
        lines += ["## 已应用的修复", "",
                  "| ID | 规则 | 位置 | 改动 | 依据 |", "| --- | --- | --- | --- | --- |"]
        for rep in applied:
            lines.append("| %s | `%s` | %s:%s | %s | %s |"
                         % (rep["id"], rep["code"], rep["file"], rep["line"],
                            _repair_display(rep).replace("|", "\\|"),
                            (rep.get("rationale") or "").replace("|", "\\|")))
        lines.append("")
    held = [r for r in payload["repairs"] if not r.get("applied")]
    if held:
        lines += ["## 刻意未改写", "",
                  "这些位置需要作者意图，工具只报告不改写：", ""]
        for rep in held:
            lines.append("- `%s` %s:%s — %s（%s）"
                         % (rep["code"], rep["file"], rep["line"],
                            rep.get("skip_reason"), rep["confidence"]))
        lines.append("")
    ver = payload.get("verification")
    if ver:
        lines += ["## 修复后复检", "",
                  "同一套检查在交付工程上重跑的结果：", "",
                  "- error: %s" % ver.get("errors"),
                  "- warn: %s" % ver.get("warns"),
                  "- note: %s" % ver.get("notes"),
                  "- 是否干净：%s" % ("是" if ver.get("clean") else "否")]
        if ver.get("remaining"):
            lines.append("- 残留 error 规则：%s" % "、".join(ver["remaining"]))
        lines.append("")
    if payload.get("error"):
        lines += ["## 失败", "", payload["error"], ""]
    return "\n".join(lines) + "\n"


def _repair_summary(repair_result, project_name, input_dir):
    if repair_result is None:
        return None
    applied = [r for r in repair_result["plan"] if r.get("applied")]
    return {
        "project": project_name,
        "planned": repair_result["counts"]["planned"],
        "applied": repair_result["counts"]["applied"],
        "skipped": repair_result["counts"]["skipped"],
        "files_changed": repair_result["counts"]["files_changed"],
        "files_copied": repair_result.get("files_copied"),
        "rules_applied": sorted({r["code"] for r in applied}),
        "confidence": {cls: sum(1 for r in repair_result["plan"]
                                if r.get("confidence") == cls)
                       for cls in (repair_mod.SAFE, repair_mod.REVIEW,
                                   repair_mod.MANUAL)},
        "verification": repair_result["verification"],
        "plan": "repair_plan.json",
        "report": "repair.md",
        "error": repair_result["error"],
    }


def _repair_change_log(repair_result, project_name):
    if repair_result is None:
        return []
    rows = []
    for rep in repair_result["plan"]:
        if not rep.get("applied"):
            continue
        after = rep.get("after")
        rows.append({
            "action": "repair_applied",
            "rule": rep["code"],
            "confidence": rep["confidence"],
            "path": "%s/%s" % (project_name, rep["file"]),
            "line": rep.get("line"),
            "before": rep.get("before"),
            "after": after if isinstance(after, str) else " + ".join(after or []),
            "reason": rep.get("rationale"),
        })
    held = [rep for rep in repair_result["plan"] if not rep.get("applied")]
    if held:
        rows.append({
            "action": "repair_skipped",
            "path": "repair_plan.json",
            "count": len(held),
            "reason": "需作者意图或缺少唯一依据，未自动改写：%s"
                      % "、".join(sorted({rep["code"] for rep in held})),
        })
    return rows


def _environment(out_dir, engines=()):
    """What this machine actually offers. Facts only, no version guessing."""
    found = {}
    for name in texbuild.ENGINES:
        path = shutil.which(name)
        if path:
            found[name] = path
    for engine in engines or ():
        if engine.get("name") and engine.get("path"):
            found.setdefault(engine["name"], engine["path"])
    return {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "engines_on_path": found,
        "engine_versions": {e["name"]: e.get("version") for e in engines or ()
                            if e.get("name")},
        "tools": {name: bool(shutil.which(name))
                  for name in ("pdfinfo", "pdftoppm", "chktex", "latexmk",
                               "bibtex", "biber")},
        "out_writable": os.access(out_dir, os.W_OK) if os.path.isdir(out_dir) else None,
    }


def _uncertainty(build, diff_summary, ref_data, included=()):
    items = []
    if build.get("mode") == "static":
        items.append({
            "kind": "no_engine",
            "note": "未做真实编译；宏包版本、字体、产物哈希、收敛证据均缺失",
        })
    if build.get("mode") == "live" and not build.get("converged"):
        items.append({
            "kind": "not_converged",
            "note": "编译轮次内辅助文件未稳定，或没有通过 PDF 有效性检查",
        })
    if build.get("mode") == "live" and build.get("converged"):
        visual = build.get("visual_check") or {}
        items.append({
            "kind": "visual_review",
            "note": ("已生成首页渲染预览，但公式、表格、浮动体和模板合规仍需人工查看 PDF"
                     if visual.get("rendered") else
                     "未生成渲染预览；请使用可用 PDF 阅读器检查公式、表格、浮动体和模板"),
        })
    if diff_summary is None:
        items.append({
            "kind": "no_revision",
            "note": "未提供改稿，跳过改前/改后对比（改得对一项未评估）",
        })
    hard = ref_data.get("hardcoded") or []
    if hard:
        items.append({
            "kind": "hand_typed_refs",
            "note": "有 %d 处手写编号，无法确认是否指向正确对象" % len(hard),
        })
    return items


def _write(out_dir, name, payload):
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    path = os.path.join(out_dir, name)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def _write_final_result(out_dir, result, case, overrides):
    """Project strict contracts and retain the complete audit in a sidecar."""
    audit = json.loads(json.dumps(result, ensure_ascii=False))
    audit["output_contract"] = case.get("output_contract")
    binding = project.bind_contract(result, case, overrides)
    if binding["projected"]:
        audit.update(binding["audit"])
        if isinstance(audit.get("artifacts"), list) and "run-record.json" not in audit["artifacts"]:
            audit["artifacts"].append("run-record.json")
        audit["contract_projection"] = {
            "result": "result.json", "note": "result.json 仅保留 output_contract 允许字段；完整审计在此文件"}
        _write(out_dir, "run-record.json", audit)
    if not binding["valid"]:
        # Supported schema shapes are conformed before this point. Preserve a
        # machine-readable warning if a case uses a constraint outside them.
        _write(out_dir, "contract-validation.json", {
            "valid": False,
            "note": "最终结果未通过内置契约校验；不得将其视为成功交付",
        })
    _write(out_dir, "result.json", result)
    return binding


def emergency_result(input_dir, out_dir, case_file, exc):
    """Leave a contract-aware record instead of dying without result.json."""
    case_path = Path(case_file or os.path.join(input_dir, "case.json"))
    case = _read_json(case_path)
    case = case if isinstance(case, dict) else {}
    reason = "未处理异常：%s: %s" % (type(exc).__name__, str(exc))
    result = {
        "case_id": case.get("case_id", case.get("id", "latex-case")),
        "skill": {"name": NAME, "version": VERSION},
        "question": case.get("question") or case.get("task"),
        "status": "error", "status_reason": [reason],
        "inputs": {}, "build": {}, "checks": {}, "refs": {}, "diff": None,
        "findings": [{"code": "HARNESS_EXCEPTION", "severity": "error",
                      "file": None, "line": None, "col": None, "snippet": "",
                      "message": reason, "root_cause": "流程在处理输入时异常终止",
                      "fix": "保留输入与 result.json，修复后从全新输出目录重跑",
                      "evidence": "入口级异常保护"}],
        "artifacts": ["result.json"], "project": {}, "repro": {"verified": False},
        "uncertainty": [{"kind": "harness_exception", "note": reason}],
        "sources": [],
        "change_log": [{"action": "aborted", "note": "未声称完成修改或编译"}],
    }
    _write_final_result(out_dir, result, case, {})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="check and build a LaTeX paper")
    parser.add_argument("--input", default="/input")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--engine", choices=texbuild.ENGINES, default=None)
    parser.add_argument("--main", help="Exact main path relative to input")
    parser.add_argument("--original", help="Original TeX for revision review")
    parser.add_argument("--revised", help="Revised TeX for revision review and default build")
    parser.add_argument("--case", help="Original case.json when --input points to a work copy")
    parser.add_argument("--baseline", help="Original project directory for auditable work-copy changes")
    parser.add_argument("--contract-values", help="Case-specific JSON values based on actual artifacts")
    parser.add_argument("--tectonic-bundle", help="Trusted local bundle for Tectonic (always cached/offline)")
    parser.add_argument("--static-only", action="store_true")
    parser.add_argument("--require", default="",
                        help="comma list of template fields, e.g. abstract,keywords")
    parser.add_argument("--max-runs", type=int, default=4)
    parser.add_argument("--build-budget", type=int, default=600,
                        help="total engine/backend seconds; reserve time for Agent and output")
    parser.add_argument("--no-repair", dest="repair", action="store_false",
                        help="diagnose only; do not emit the repaired project copy")
    parser.add_argument("--include-review", action="store_true",
                        help="also apply review-confidence repairs (e.g. add a bibliography)")
    parser.add_argument("--no-verify-repair", dest="verify_repair", action="store_false",
                        help="apply repairs without re-running the checks on the copy")
    parser.add_argument("--repair-project", default="repaired",
                        help="directory name of the repaired copy inside --out")
    parser.add_argument("--allow-static-success", action="store_true",
                        help="let a clean static-only check report success when no engine exists")
    parser.set_defaults(repair=True, verify_repair=True)
    args = parser.parse_args(argv)
    required = [x.strip() for x in args.require.split(",") if x.strip()]
    if not 1 <= args.max_runs <= 6:
        parser.error("--max-runs must be in 1..6")
    if not 10 <= args.build_budget <= 750:
        parser.error("--build-budget must be in 10..750 seconds")
    if args.contract_values:
        try:
            custom = json.loads(Path(args.contract_values).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            parser.error("--contract-values is unreadable or invalid JSON: %s" % exc)
    else:
        custom = {}
    if not isinstance(custom, dict):
        parser.error("--contract-values must be a JSON object")
    case = _read_json(Path(args.case) if args.case
                      else Path(args.input) / "case.json")
    case = case if isinstance(case, dict) else {}
    try:
        return run(os.path.abspath(args.input), os.path.abspath(args.out), args.engine, required, args.max_runs,
                   main_name=args.main, original_name=args.original, revised_name=args.revised,
                   case_file=args.case, overrides=custom, bundle=args.tectonic_bundle,
                   static_only=args.static_only, build_budget=args.build_budget,
                   baseline_dir=args.baseline, repair_enabled=args.repair,
                   include_review=args.include_review, verify_repair=args.verify_repair,
                   allow_static_success=args.allow_static_success or
                   bool(case.get("allow_static_success")),
                   repair_project=args.repair_project)
    except Exception as exc:
        emergency_result(os.path.abspath(args.input), os.path.abspath(args.out), args.case, exc)
        sys.stderr.write("harness aborted; result.json records the failure: %s: %s\n"
                         % (type(exc).__name__, str(exc)))
        return 2


if __name__ == "__main__":
    sys.exit(main())
