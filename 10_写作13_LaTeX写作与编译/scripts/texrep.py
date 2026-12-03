"""Reproduction manifest: the list of facts someone else needs to rebuild it.

The requirement is concrete -- "another person, following your record of
template version, package and font versions, compile command and rounds, gets
the same output" -- so the deliverable is a list of facts, not a paragraph of
advice.

The rule this module follows: **never write what was not observed.** When no
engine is present, the manifest is still produced (the author needs the
skeleton, and the gaps are the point), but every item that could only come
from a real run is listed under `missing` with the command that would fill it,
and `verified` stays false. A manifest that quietly claims "reproducible"
without a log, a hash or a version is worse than no manifest: it is a promise
the author cannot keep.

Where the facts come from:

    engine + version    `pdflatex --version` first line, or the .log banner
    package versions    \\listfiles output in the .log
    fonts               External font / font shape lines in the .log
    class file          sha256 of the .cls when it is supplied
    sources             sha256 of every .tex/.bib/.cls that went in
    command + rounds    what build.py actually ran, with exit codes
    product             sha256 of .pdf/.aux per round
"""

import hashlib
import io
import os
import re

LISTFILE = re.compile(r"^\s*\*\s*(\S+)\s+(.*)$")
FONT_EXTERNAL = re.compile(r"External font \\`([^']+)'")
FONT_FILE = re.compile(r"<([^<>]+\.(?:pfb|otf|ttf|pfb|tfm))>")
ENGINE_BANNER = re.compile(r"(pdfTeX|XeTeX|LuaTeX|TeX).*?(\d+\.\d+[\w.-]*)?")


def sha256_file(path):
    if not path or not os.path.exists(path):
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_info(path):
    info = {"path": os.path.basename(path), "sha256": sha256_file(path)}
    try:
        info["bytes"] = os.path.getsize(path)
    except OSError:
        info["bytes"] = None
    return info


def packages_from_log(log_text):
    """\\listfiles output: ` *geometry.sty  2020/01/02 v5.9 Page Geometry`."""
    found = {}
    for line in log_text.splitlines():
        match = LISTFILE.match(line)
        if not match:
            continue
        name = match.group(1)
        rest = match.group(2).strip()
        if not name.endswith((".sty", ".cls", ".def", ".cfg", ".fd")):
            continue
        date = ""
        version = ""
        date_match = re.match(r"(\d{4}[-/]\d{2}[-/]\d{2})(?:\s+(\S+))?", rest)
        if date_match:
            date = date_match.group(1)
            version = date_match.group(2)
        found[name] = {"file": name, "date": date, "version": version}
    return [found[k] for k in sorted(found)]


def fonts_from_log(log_text):
    names = set()
    for match in FONT_EXTERNAL.finditer(log_text):
        names.add(match.group(1))
    for match in FONT_FILE.finditer(log_text):
        names.add(os.path.basename(match.group(1)))
    return sorted(names)


def packages_from_source(scan):
    out = []
    for cmd in scan["commands"]:
        if cmd["name"] not in ("usepackage", "RequirePackage"):
            continue
        arg = cmd.get("arg") or ""
        for name in arg.split(","):
            name = name.strip()
            if name and name not in [p["name"] for p in out]:
                out.append({"name": name, "line": cmd["line"],
                            "version": None, "date": None})
    return out


def document_info(scan, base_dir):
    src = scan["source"]
    text = src.text
    match = re.search(r"\\documentclass\s*(\[[^\]]*\])?\s*\{([^}]*)\}", text)
    info = {"class": None, "options": "", "declared_at": None,
            "class_file": None}
    if match:
        info["options"] = (match.group(1) or "").strip("[]")
        info["class"] = match.group(2).strip()
        info["declared_at"] = src.pos(match.start())[0]
        for ext in (".cls",):
            candidate = os.path.join(base_dir or "", info["class"] + ext)
            if os.path.exists(candidate):
                info["class_file"] = _file_info(candidate)
    return info


def build_manifest(scan, ref_info, build, sources, out_dir, bib_files=None):
    """Assemble the manifest data and a human-readable sheet."""
    base_dir = os.path.dirname(scan["source"].path)
    log_text = build.get("log") or ""
    live = build.get("mode") == "live"
    engine = build.get("engine") or {}
    doc = document_info(scan, base_dir)

    packages = packages_from_log(log_text) if log_text else []
    package_source = "log"
    if not packages:
        packages = packages_from_source(scan)
        package_source = "source"
    fonts = fonts_from_log(log_text) if log_text else []

    outputs = []
    if live:
        base = os.path.splitext(scan["source"].name)[0]
        for ext in (".pdf", ".aux", ".log", ".bbl", ".toc"):
            path = os.path.join(out_dir, base + ext)
            if os.path.exists(path):
                outputs.append(_file_info(path))

    command = ""
    if build.get("runs"):
        command = build["runs"][0].get("cmd", "")

    missing = []
    if not live:
        missing.append({"item": "引擎与版本",
                        "why": "本机未检测到 TeX 发行版",
                        "how": "安装 TeX Live 后运行 pdflatex --version"})
        missing.append({"item": "宏包实际版本",
                        "why": "版本写在 .log 的 \\listfiles 输出里，需要真实编译",
                        "how": "在导言区加 \\listfiles 后编译一次"})
        missing.append({"item": "字体清单",
                        "why": "字体加载信息只出现在 .log",
                        "how": "编译后从 .log 提取 External font 行"})
        missing.append({"item": "产物哈希",
                        "why": "没有编译就没有 .pdf 可哈希",
                        "how": "编译成功后对 .pdf 计算 sha256"})
        missing.append({"item": "实际轮次与收敛证据",
                        "why": "轮次由 .aux 是否变化决定，静态无法观察",
                        "how": "连续编译直到 .aux 哈希不变"})
    else:
        if not packages:
            missing.append({"item": "宏包版本",
                            "why": "日志中没有 \\listfiles 输出",
                            "how": "在导言区加 \\listfiles 后重编译"})
        if not fonts:
            missing.append({"item": "字体清单",
                            "why": "日志中没有字体加载记录",
                            "how": "确认日志完整，或改用 pdffonts 检查产物"})

    data = {
        "verified": bool(live and build.get("converged")),
        "evidence": "log" if live else "static",
        "toolchain": {
            "engine": engine.get("name"),
            "version": engine.get("version"),
            "command": command,
            "shell_escape": False,
            "rounds_run": len(build.get("runs") or []),
            "planned_runs": (build.get("planned") or {}).get("planned_runs"),
        },
        "document": doc,
        "packages": packages,
        "package_source": package_source,
        "fonts": fonts,
        "sources": [_file_info(s) for s in sources],
        "bib": [_file_info(b) for b in (bib_files or [])],
        "outputs": outputs,
        "missing": missing,
        "counters": ref_info.get("counters", {}),
    }
    return data, render_markdown(data, scan, ref_info, build)


def render_markdown(data, scan, ref_info, build):
    lines = []
    add = lines.append
    add("# 复现清单")
    add("")
    add("> 本清单由脚本从源码%s生成。%s"
        % ("与编译日志" if data["evidence"] == "log" else "静态生成（无编译引擎）",
           "已通过真实编译验证。" if data["verified"]
           else "**未经过真实编译验证**，下列 missing 项需补齐后才可称为可复现。"))
    add("")
    add("## 1. 工具链")
    add("")
    add("| 项 | 值 |")
    add("|-|-|")
    add("| 引擎 | %s |" % (data["toolchain"]["engine"] or "未检测到"))
    add("| 版本 | %s |" % (data["toolchain"]["version"] or "未知"))
    add("| 编译命令 | `%s` |" % (data["toolchain"]["command"] or "未执行"))
    add("| 允许 shell-escape | 否（`-no-shell-escape`） |")
    add("| 实际轮次 | %s |" % data["toolchain"]["rounds_run"])
    add("| 预期轮次 | %s |" % (data["toolchain"]["planned_runs"] or "未推演"))
    add("")
    add("## 2. 模板")
    add("")
    doc = data["document"]
    add("| 项 | 值 |")
    add("|-|-|")
    add("| 文档类 | `%s` |" % (doc["class"] or "未知"))
    add("| 选项 | `%s` |" % (doc["options"] or "无"))
    add("| 声明于 | %s |" % ("第 %d 行" % doc["declared_at"]
                             if doc["declared_at"] else "未找到"))
    if doc["class_file"]:
        add("| 类文件哈希 | `%s` |" % (doc["class_file"]["sha256"] or "")[:16])
    else:
        add("| 类文件 | 未提供（使用发行版自带版本） |")
    add("")
    add("## 3. 宏包")
    add("")
    if data["packages"]:
        add("| 宏包 | 日期 | 版本 |")
        add("|-|-|-|")
        for pkg in data["packages"]:
            add("| `%s` | %s | %s |"
                % (pkg.get("file") or pkg.get("name"),
                   pkg.get("date") or "-", pkg.get("version") or "-"))
    else:
        add("（未能确定）")
    add("")
    add("## 4. 字体")
    add("")
    if data["fonts"]:
        for font in data["fonts"][:30]:
            add("- `%s`" % font)
    else:
        add("（未能确定；字体信息只在 .log 中出现）")
    add("")
    add("## 5. 输入文件")
    add("")
    add("| 文件 | 字节 | sha256（前 16 位） |")
    add("|-|-|-|")
    for item in data["sources"] + data["bib"]:
        add("| `%s` | %s | `%s` |"
            % (item["path"], item["bytes"],
               (item["sha256"] or "")[:16]))
    add("")
    add("## 6. 轮次")
    add("")
    planned = build.get("planned") or {}
    for step in planned.get("steps", []):
        add("%d. `%s` — %s" % (step["step"], step["tool"], step["why"]))
    if not planned.get("steps"):
        add("（未推演）")
    add("")
    add("收敛判据：%s" % (planned.get("convergence") or "连续两轮 .aux 不变"))
    if build.get("runs"):
        add("")
        add("实际执行：")
        for run in build["runs"]:
            add("- 第 %d 轮，退出码 %s，.aux 指纹 %s"
                % (run["run"], run["exit"], run.get("aux") or "无"))
    add("")
    add("## 7. 产物")
    add("")
    if data["outputs"]:
        add("| 文件 | 字节 | sha256（前 16 位） |")
        add("|-|-|-|")
        for item in data["outputs"]:
            add("| `%s` | %s | `%s` |"
                % (item["path"], item["bytes"],
                   (item["sha256"] or "")[:16]))
    else:
        add("（未生成；静态模式下不产出 .pdf）")
    add("")
    if data["missing"]:
        add("## 8. 尚未确定的项")
        add("")
        add("| 项 | 为什么缺 | 怎么补 |")
        add("|-|-|-|")
        for item in data["missing"]:
            add("| %s | %s | %s |" % (item["item"], item["why"], item["how"]))
        add("")
    add("## 附：编号规模")
    add("")
    counters = data["counters"] or {}
    add("章节 %s、图 %s、表 %s、公式 %s —— 复现后应得到同样数量。"
        % (counters.get("section", "?"), counters.get("figure", "?"),
           counters.get("table", "?"), counters.get("equation", "?")))
    return "\n".join(lines) + "\n"


def write(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
