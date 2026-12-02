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
import sys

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

VERSION = "1.0.0"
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
        return sorted(set(named))
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in ("__pycache__", ".git", "output")]
        for name in filenames:
            if name.lower().endswith(".tex"):
                found.append(os.path.join(dirpath, name))
    return sorted(found)


def pick_main(tex_files):
    """The main file is the one with \\documentclass; size breaks ties."""
    mains = []
    for path in tex_files:
        try:
            text, _enc = texscan.read_text(path)
        except OSError:
            continue
        if "\\documentclass" in text:
            mains.append((os.path.getsize(path), path, text))
    if not mains:
        return None, []
    mains.sort(key=lambda item: -item[0])
    return mains[0][1], [item[1] for item in mains]


def classify(files):
    """Split candidates into (original, revised) by name, else by mtime."""
    revised = [f for f in files
               if any(h in os.path.basename(f).lower() for h in REVISED_HINTS)]
    original = [f for f in files
                if any(h in os.path.basename(f).lower() for h in ORIGINAL_HINTS)]
    if revised and original:
        return original[0], revised[0]
    if len(files) == 2:
        first, second = files
        if os.path.getmtime(second) >= os.path.getmtime(first):
            return first, second
        return second, first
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


def resolve_includes(main_path, limit=60):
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
    pattern = re.compile(r"\\(?:input|include|subfile)\s*\{([^}]+)\}")
    while queue and len(order) < limit:
        path = queue.pop(0)
        try:
            text, _enc = texscan.read_text(path)
        except OSError:
            continue
        base = os.path.dirname(path)
        for match in pattern.finditer(text):
            raw = match.group(1).strip()
            if not raw or "\\" in raw:
                continue
            candidates = [os.path.join(base, raw),
                          os.path.join(base, raw + ".tex")]
            resolved = next((c for c in candidates if os.path.exists(c)), None)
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


def run(input_dir, out_dir, engine_name=None, required=(), max_runs=4):
    if not os.path.isdir(input_dir):
        sys.stderr.write("input directory does not exist: %s\n" % input_dir)
        return 2
    if os.path.exists(out_dir) and not os.path.isdir(out_dir):
        # Writing "into" a regular file raises IsADirectoryError deep inside
        # io.open, which surfaces as a traceback rather than a message.
        sys.stderr.write("output path exists and is not a directory: %s\n"
                         % out_dir)
        return 2
    case = _read_json(os.path.join(input_dir, "case.json"))
    case_id = str(case.get("case_id") or case.get("id") or "latex-case")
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
    }

    tex_files = find_tex(input_dir, case)
    if not tex_files:
        result["status_reason"] = ["输入目录中没有 .tex 文件"]
        _write(out_dir, "result.json", result)
        sys.stderr.write("no .tex found under %s\n" % input_dir)
        return 2

    main_path, all_mains = pick_main(tex_files)
    if main_path is None:
        result["status_reason"] = [
            "%d 个 .tex 文件中没有找到 \\documentclass，无法确定主文件"
            % len(tex_files)]
        _write(out_dir, "result.json", result)
        return 2

    bib_files, support = related_files(main_path, input_dir)
    bib_texts = {}
    for path in bib_files:
        text, _enc = texscan.read_text(path)
        bib_texts[path] = text

    scan = texscan.scan_file(main_path)
    findings, stats = texcheck.run(scan, required)

    # \input / \include: check the children too, and pool their labels so a
    # \ref in the main file to a label in a chapter is not called undefined.
    included, missing_includes = resolve_includes(main_path)
    include_scans = []
    extra_labels = {}
    for path in included:
        sub = texscan.scan_file(path)
        include_scans.append(sub)
        extra_labels.update(texrefs.collect_labels(sub))
        sub_findings, _sub_stats = texcheck.run(
            sub, fragment=True, packages=texcheck.loaded_packages(scan))
        findings.extend(sub_findings)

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
                                             extra_labels=extra_labels)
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

    engines = texbuild.detect_engines()
    chosen = None
    if engines:
        if engine_name:
            chosen = next((e for e in engines if e["name"] == engine_name), None)
        chosen = chosen or engines[0]

    if chosen:
        build = texbuild.run_live(main_path, chosen, out_dir, max_runs=max_runs)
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
            "message": "本机未检测到 TeX 发行版，本次为源码级静态检查",
            "root_cause": "静态检查能覆盖源码层面的绝大多数编译失败原因，"
                          "但无法确认宏包/字体版本，也无法给出产物哈希",
            "fix": "安装 TeX Live（或 MiKTeX）后重跑，即可得到真实 .log 与 .pdf",
            "evidence": "PATH 中未找到 %s"
                        % "/".join(texbuild.ENGINES),
        })

    diff_findings, diff_summary = [], None
    original, revised = classify(all_mains)
    if original and revised and original != revised:
        old_scan = texscan.scan_file(original)
        new_scan = (scan if os.path.abspath(revised)
                    == os.path.abspath(main_path) else texscan.scan_file(revised))
        diff_findings, diff_summary = texdiff.compare(old_scan, new_scan)
        diff_summary["original"] = os.path.basename(original)
        diff_summary["revised"] = os.path.basename(revised)
        findings = findings + diff_findings

    manifest, markdown = texrep.build_manifest(
        scan, ref_data, build,
        sources=[main_path] + included + support, out_dir=out_dir,
        bib_files=bib_files)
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
        reasons.append("未检测到 TeX 引擎，编译仅做静态推演（evidence=static）")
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
        "build": {
            "mode": build.get("mode"),
            "engine": (build.get("engine") or {}).get("name"),
            "engine_version": (build.get("engine") or {}).get("version"),
            "converged": build.get("converged"),
            "runs": len(build.get("runs") or []),
            "planned_runs": (build.get("planned") or {}).get("planned_runs"),
            "round_plan": (build.get("planned") or {}).get("steps", []),
            "would_add": build.get("would_add", []),
        },
        "checks": {"errors": errors, "warns": warns, "notes": notes,
                   "stats": stats},
        "refs": {"stats": ref_data["stats"],
                 "counters": ref_data["counters"],
                 "documentclass": ref_data["documentclass"]},
        "diff": diff_summary,
        "findings": findings,
        "artifacts": ["result.json", "diagnostics.json", "diagnostics.md",
                      "label_map.json", "reproduce.md", "reproduce.json"],
        "repro": {"verified": manifest["verified"],
                  "evidence": manifest["evidence"],
                  "path": "reproduce.md",
                  "missing": [m["item"] for m in manifest["missing"]]},
        "uncertainty": _uncertainty(build, diff_summary, ref_data, included),
    })

    _write(out_dir, "result.json", result)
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
    parser.add_argument("--engine", default=None,
                        help="latexmk|pdflatex|xelatex|lualatex")
    parser.add_argument("--require", default="",
                        help="comma list of template fields, e.g. abstract,keywords")
    parser.add_argument("--max-runs", type=int, default=4)
    args = parser.parse_args(argv)
    required = [x.strip() for x in args.require.split(",") if x.strip()]
    return run(os.path.abspath(args.input), os.path.abspath(args.out),
               args.engine, required, args.max_runs)


if __name__ == "__main__":
    sys.exit(main())
