"""Harbor entry point: /input -> /app/output.

The order mirrors how the four requirements nest:

  1. scan      -- build the positioned state every later step needs;
  2. check     -- structural problems, which decide whether it compiles;
  3. resolve   -- refs, cites and numbering, which decide whether it is right;
  4. build     -- compile for real when an engine exists, otherwise plan the
                  round sequence and say plainly that nothing was compiled;
  5. diff      -- when an original and a revision are both supplied, report
                  what changed and whether the change explains itself;
  6. manifest  -- the facts someone else needs to reproduce the product.

Nothing is claimed that was not observed. `status` distinguishes "checked and
clean" from "checked and found problems" from "could not check at all", and
`repro.verified` is false whenever no log exists to back it.
"""

import argparse
import io
import json
import os
import re
import shutil
import sys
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

VERSION = "1.1.0"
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
    """The main file is the one with \\documentclass; size breaks ties."""
    mains = []
    for path in tex_files:
        try:
            text, _enc = texscan.read_text(path)
        except OSError:
            continue
        if re.search(r"(?m)^\s*\\documentclass\b", text):
            mains.append((os.path.getsize(path), path, text))
    if not mains:
        return None, []
    mains.sort(key=lambda item: -item[0])
    return mains[0][1], [item[1] for item in mains]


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
    pattern = re.compile(r"\\(?:input|include|subfile)\s*(?:\{([^}]+)\}|([^\s%{}]+))")
    while queue and len(order) < limit:
        path = queue.pop(0)
        try:
            text, _enc = texscan.read_text(path)
        except OSError:
            continue
        base = os.path.dirname(path)
        src_scan = texscan.scan_file(path)
        ignores = [(r["start"], r["end"]) for k in ("comments","verbatim") for r in src_scan[k]]
        for match in pattern.finditer(text):
            if any(a <= match.start() < b for a,b in ignores):
                continue
            raw = (match.group(1) or match.group(2)).strip()
            if not raw or "\\" in raw:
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
    return order, missing


def run(input_dir, out_dir, engine_name=None, required=(), max_runs=4, *, main_name=None,
        original_name=None, revised_name=None, case_file=None, overrides=None, bundle=None,
        static_only=False):
    if not os.path.isdir(input_dir):
        sys.stderr.write("input directory does not exist: %s\n" % input_dir)
        return 2
    if os.path.exists(out_dir) and not os.path.isdir(out_dir):
        # Writing "into" a regular file raises IsADirectoryError deep inside
        # io.open, which surfaces as a traceback rather than a message.
        sys.stderr.write("output path exists and is not a directory: %s\n"
                         % out_dir)
        return 2
    if input_dir == out_dir:
        sys.stderr.write("use a distinct output directory\n")
        return 2
    case_path = Path(case_file or os.path.join(input_dir, "case.json"))
    case = _read_json(case_path)
    case = case if isinstance(case, dict) else {}
    case_id = case.get("case_id", case.get("id", "latex-case"))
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
        "sources": [],
        "change_log": [],
    }

    def fail(reason):
        result["status_reason"] = [reason]
        result["uncertainty"].append({"kind": "input_unusable", "note": reason})
        project.bind_contract(result, case, overrides or {})
        _write(out_dir, "result.json", result)
        return 2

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
        report.add("INPUT_NOT_FOUND", texcheck.ERROR, offset=miss["offset"],
                   message="\\input{%s} 指向的文件不存在" % miss["raw"],
                   root_cause="TeX 报 File `%s.tex' not found 并中断编译；"
                              "多半是重命名或移动文件后忘了改主文件"
                              % miss["raw"],
                   fix="把文件放回该路径，或把 \\input 的参数改成实际文件名",
                   evidence="在 %s 中引用，同目录下找不到 %s 或 %s.tex"
                            % (miss["file"], miss["raw"], miss["raw"]))
        findings.extend(report.items)

    ref_findings, ref_data = texrefs.resolve(scan, bib_files, bib_texts,
                                             os.path.dirname(main_path),
                                             extra_labels=extra_labels, include_scans=include_scans)
    findings = findings + ref_findings

    all_labels = {l["key"]: l for l in ref_data["labels"]}
    for sub in include_scans:
        report = texcheck.Report(sub["source"])
        for miss in texrefs.unresolved_refs(sub, all_labels):
            report.add("UNDEFINED_REF", texcheck.ERROR, offset=miss["offset"],
                       message="\\%s{%s} 没有对应的 \\label（子文件 %s）"
                               % (miss["cmd"], miss["key"],
                                  sub["source"].name),
                       root_cause="成品里印出 ??；编译能通过，容易被漏掉",
                       fix="确认 \\label{%s} 是否存在或拼错" % miss["key"],
                       evidence="全文（含 %d 个子文件）共 %d 个标签"
                                % (len(included), len(all_labels)),
                       key=miss["key"])
        findings.extend(report.items)

    desired = engine_name or case.get("engine")
    if not desired and any(c["name"] in ("setmainfont", "setsansfont", "setCJKmainfont") or
                           (c["name"] in ("usepackage", "documentclass") and
                            re.search(r"\b(?:fontspec|xeCJK|ctex|ctexart|ctexrep|ctexbook)\b", c.get("arg") or ""))
                           for c in scan["commands"]):
        desired = "xelatex"
    engines = [] if static_only else texbuild.detect_engines(desired) if isinstance(desired, str) or desired is None else []
    if not engines and not static_only and desired == "xelatex" and not (engine_name or case.get("engine")):
        engines = texbuild.detect_engines("tectonic")
    chosen = engines[0] if engines else None

    if chosen:
        build = texbuild.run_live(Path(out_dir) / staged["main"], chosen, out_dir,
                                 max_runs=max_runs, bundle=bundle)
        build["planned"] = texbuild.plan_rounds(scan, ref_data)
        parsed = build.get("parsed") or {}
        for err in parsed.get("errors", []):
            findings.append({
                "code": "COMPILE_ERROR",
                "severity": texcheck.ERROR,
                "file": err.get("file") or scan["source"].name,
                "line": err.get("line"),
                "col": None,
                "snippet": (err.get("context") or "")[:90],
                "message": err.get("message", ""),
                "root_cause": err.get("root_cause", ""),
                "fix": err.get("fix", ""),
                "evidence": "编译日志原样提取",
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
                "fix": "改写该句、缩小图片宽度，或用 \\sloppy",
                "evidence": "编译日志 Overfull/Underfull 行",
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
    if original and revised and original != revised:
        old_scan = texscan.scan_file(original)
        new_scan = (scan if os.path.abspath(revised)
                    == os.path.abspath(main_path) else texscan.scan_file(revised))
        diff_findings, diff_summary = texdiff.compare(old_scan, new_scan)
        diff_summary["original"] = os.path.basename(original)
        diff_summary["revised"] = os.path.basename(revised)
        texrep.write(os.path.join(out_dir, "changes.diff"), project.diff(original, revised, Path(input_dir)))
        findings = findings + diff_findings

    build_paths = {}
    for k in ("pdf_path", "log_path", "recorder_path", "dependency_path"):
        if build.get(k):
            build_paths[k] = Path(build[k]).relative_to(out_dir).as_posix()
    staged_unchanged = project.verify_staged(out_dir, staged["inputs"])
    if not staged_unchanged:
        build_paths.pop("pdf_path", None)
    artifact_list = ["result.json", "diagnostics.json", "diagnostics.md",
                     "label_map.json", "reproduce.md", "reproduce.json"]
    artifact_list.extend(row["path"] for row in staged["inputs"])
    artifact_list.extend(build_paths.values())
    if diff_summary is not None:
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

    order = {texcheck.ERROR: 0, texcheck.WARN: 1, texcheck.NOTE: 2}
    findings.sort(key=lambda f: (order.get(f["severity"], 3),
                                 f.get("line") or 0, f["code"]))

    errors = sum(1 for f in findings if f["severity"] == texcheck.ERROR)
    warns = sum(1 for f in findings if f["severity"] == texcheck.WARN)
    notes = sum(1 for f in findings if f["severity"] == texcheck.NOTE)

    reasons = []
    status = "success"
    if errors:
        status = "partial"
        reasons.append("检出 %d 处会导致编译失败或成品错误的问题" % errors)
    if not build.get("engine"):
        status = "partial" if status == "success" else status
        reasons.append("未启用或找不到所需 TeX 引擎；仅作静态推演")
    elif not build.get("converged") or "pdf_path" not in build_paths:
        status = "partial"
        reasons.append(build.get("error") or "没有可核实的收敛 PDF，或源码在编译时发生变化")
    if staged["skipped"]:
        status = "partial"
        reasons.append("有供复编参考的项目文件未能复制，见 project.skipped")
    if warns:
        reasons.append("%d 处警告需人工判断" % warns)
    if diff_summary and diff_summary.get("unannotated"):
        reasons.append("改稿有 %d 处数值变动未注明原因，需作者确认"
                       % diff_summary["unannotated"])
    if not reasons:
        reasons = ["源码结构完整、引用全部解析，无阻断性问题"]

    result.update({
        "status": status,
        "status_reason": reasons,
        "inputs": {
            "main": os.path.basename(main_path),
            "tex_files": [os.path.basename(p) for p in tex_files],
            "included": [os.path.basename(p) for p in included],
            "bib": [os.path.basename(p) for p in bib_files],
            "support": [os.path.basename(p) for p in support],
            "original": os.path.basename(original) if original else None,
            "revised": os.path.basename(revised) if revised else None,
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
        "findings": findings,
        "artifacts": artifact_list,
        "repro": {"verified": manifest["verified"],
                  "evidence": manifest["evidence"],
                  "path": "reproduce.md",
                  "missing": [m["item"] for m in manifest["missing"]]},
        "uncertainty": _uncertainty(build, diff_summary, ref_data, included),
        "sources": [{"path": x["input"], "sha256": x["sha256"]} for x in staged["inputs"]],
        "change_log": [{"action": "staged_project", "path": staged["main"],
                        "note": "保留可编辑源码的字节及相对目录，没有自动改写科研事实"}] +
                      ([{"action": "comparison", "path": "changes.diff",
                         "original": diff_summary["original"], "revised": diff_summary["revised"]}]
                       if diff_summary is not None else []),
    })
    if build.get("error"):
        result["uncertainty"].append({"kind": "compile_failure", "note": build["error"]})
    diagnostics = {
        "skill": {"name": NAME, "version": VERSION},
        "main": os.path.basename(main_path),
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
    project.bind_contract(result, case, overrides or {})
    _write(out_dir, "result.json", result)

    sys.stdout.write(
        "harness: %s case=%s mode=%s errors=%d warns=%d labels=%d\n"
        % (status, case_id, build.get("mode"), errors, warns,
           ref_data["stats"]["labels"]))
    return 0 if status in ("success", "partial") else 1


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
            "note": "编译轮次内 .aux 未稳定，交叉引用可能仍为 ??",
        })
    if diff_summary is None:
        items.append({
            "kind": "no_revision",
            "note": "未提供改稿，跳过改前/改后对比（改得对一项未评估）",
        })
    if included:
        items.append({
            "kind": "split_source",
            "note": "有 %d 个子文件经 \\input 引入：其结构问题已检查、标签已并入"
                    "解析表，但编号模拟只覆盖主文件"
                    % len(included),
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


def main(argv=None):
    parser = argparse.ArgumentParser(description="check and build a LaTeX paper")
    parser.add_argument("--input", default="/input")
    parser.add_argument("--out", default="/app/output")
    parser.add_argument("--engine", choices=texbuild.ENGINES, default=None)
    parser.add_argument("--main", help="Exact main path relative to input")
    parser.add_argument("--original", help="Original TeX for revision review")
    parser.add_argument("--revised", help="Revised TeX for revision review and default build")
    parser.add_argument("--case", help="Original case.json when --input points to a work copy")
    parser.add_argument("--contract-values", help="Case-specific JSON values based on actual artifacts")
    parser.add_argument("--tectonic-bundle", help="Trusted local bundle for Tectonic (always cached/offline)")
    parser.add_argument("--static-only", action="store_true")
    parser.add_argument("--require", default="",
                        help="comma list of template fields, e.g. abstract,keywords")
    parser.add_argument("--max-runs", type=int, default=4)
    args = parser.parse_args(argv)
    required = [x.strip() for x in args.require.split(",") if x.strip()]
    if not 1 <= args.max_runs <= 6:
        parser.error("--max-runs must be in 1..6")
    custom = _read_json(args.contract_values) if args.contract_values else {}
    if not isinstance(custom, dict):
        parser.error("--contract-values must be a JSON object")
    return run(os.path.abspath(args.input), os.path.abspath(args.out), args.engine, required, args.max_runs,
               main_name=args.main, original_name=args.original, revised_name=args.revised,
               case_file=args.case, overrides=custom, bundle=args.tectonic_bundle, static_only=args.static_only)


if __name__ == "__main__":
    sys.exit(main())
