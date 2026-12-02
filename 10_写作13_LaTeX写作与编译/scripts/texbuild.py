"""Compile, or explain what a compilation would do.

Two modes, chosen by what the machine actually has:

  live    a TeX engine was found. Run the round sequence, then read the .log
          and report *every* error with file, line and cause -- not the first
          one. This is the whole point: `-halt-on-error` gives you the first
          error and hides the nineteen behind it, which is exactly the
          behaviour the task complains about.

  static  no engine. Simulate the round sequence from the source graph: say
          how many runs the document needs, why each one is needed, and what
          signal tells you it has converged. No claim of "compiled" is made.

The static mode is not a pretend compile, and the difference is enforced in
the data: `evidence` is `"static"`, `converged` is `None`, and every item that
only a real run could produce is listed under `would_add`. A skill that
misreports compilation would be worse than one that does not compile at all.

Security default: engines are invoked with `-no-shell-escape`. A .tex file is
a program; `\\write18{...}` runs shell commands. Compiling someone else's
source with shell escape enabled is remote code execution by another name.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys

ERROR = "error"
WARN = "warn"
NOTE = "note"

ENGINES = ("latexmk", "pdflatex", "xelatex", "lualatex")

# Symptom -> (root cause, fix). The left column is the string TeX prints; the
# right column is what the author has to change. This table is the difference
# between a log dump and a diagnosis, so it is ordered most-specific first.
ROOT_CAUSE = [
    (r"File `([^']+)' not found",
     "宏包、图片或 .bib 文件不在搜索路径上",
     "确认文件名与扩展名；图片用 \\graphicspath{{figures/}}，"
     "或把编译目录切到文件所在处"),
    (r"Undefined control sequence",
     "命令未定义：宏包没加载，或命令名拼错",
     "查该命令属于哪个宏包并 \\usepackage 之；若是自定义命令，"
     "确认定义在 \\begin{document} 之前"),
    (r"Missing \\$ inserted",
     "在文本模式用了数学符号（_ ^ 等），或数学公式里直接写了中文",
     "把片段放进 $...$；数学里的中文用 \\text{} 包起来"),
    (r"Missing [{}] inserted",
     "花括号或参数不配对",
     "从报错行往上找最近的未闭合 {，成对补全"),
    (r"Extra }",
     "多了一个右花括号",
     "删掉多余 }；常见于 \\newcommand 参数个数与实际不符"),
    (r"Runaway argument",
     "某个命令的参数一路吞到文件末尾：漏了闭合括号",
     "定位该命令，检查多行参数是否在行尾漏了 }"),
    (r"Misplaced alignment tab character &",
     "& 出现在表格环境之外，或本意是字面 &",
     "转义成 \\&；或补上 \\begin{tabular}"),
    (r"Missing \\begin\{document\}",
     "\\begin{document} 之前出现了正文内容或未闭合的环境",
     "把正文内容移到 \\begin{document} 之后；检查导言区环境是否闭合"),
    (r"LaTeX Error: \\begin\{(\w+)\} on input line (\d+) ended by \\end\{(\w+)\}",
     "环境错配：\\begin 与 \\end 名字不同",
     "把 \\end 改成与 \\begin 同名；或补上缺失的 \\end"),
    (r"LaTeX Error: Can be used only in preamble",
     "\\usepackage 之类只能出现在导言区",
     "把该命令移到 \\begin{document} 之前"),
    (r"LaTeX Error: Option clash for package (\w+)",
     "同一宏包被用不同选项加载了两次",
     "合并成一处 \\usepackage[选项]{包名}"),
    (r"No \\\\title given|Missing \\\\maketitle",
     "调用了 \\maketitle 但没有 \\title",
     "在导言区补 \\title{...}"),
    (r"Undefined color",
     "颜色名未定义",
     "先 \\usepackage{xcolor} 或 \\definecolor"),
    (r"Too many }'s",
     "右花括号多于左花括号",
     "检查该段落里的括号配对"),
    (r"Emergency stop",
     "遇到无法继续的致命错误（通常是上面某条错误的后果）",
     "先修上面最近的一条真实错误，本行多半会自行消失"),
    (r"TeX capacity exceeded",
     "递归或内存超限：宏自我调用，或表格/公式过大",
     "检查 \\newcommand 是否间接调用了自己；拆分超大表格"),
    (r"Missing number, treated as zero",
     "本该是数字的参数为空或写成了命令",
     "检查长度参数（如 \\hspace{}、\\includegraphics[width=]）是否给值"),
    (r"Illegal unit of measure",
     "长度缺少单位",
     "补上 cm/mm/pt/em 之类单位"),
    (r"Double superscript|Double subscript",
     "同一位置写了两个上标或两个下标",
     "合并成 a^{x+y} 而不是 a^x^y"),
    (r"Package .* Error: .* already defined",
     "命令或环境被重复定义",
     "去掉重复的 \\newcommand，或改用 \\renewcommand"),
    (r"There were undefined references|Reference `([^']+)' undefined",
     "引用未解析：需要再编译一轮，或 \\label 不存在",
     "先再跑一轮；若仍报，则是 \\label 拼写/缺失问题"),
    (r"Citation `([^']+)' undefined",
     "文献键不在 .bib 中，或 bibtex 尚未运行",
     "核对键名；按 latex→bibtex→latex→latex 顺序重跑"),
    (r"Label `([^']+)' multiply defined",
     "同一 \\label 定义了两次",
     "改成唯一键名，否则所有 \\ref 都指向最后一次定义"),
    (r"Rerun to get cross-references right|Label\(s\) may have changed",
     "编号在上一轮发生了变化，需要再编译一轮",
     "继续编译，直到日志里不再出现本提示（或 .aux 不再变化）"),
    (r"Overfull \\hbox \(([\d.]+)pt too wide\)",
     "一行超出页宽（不阻断编译，但成品有黑框或文字出界）",
     "改写该句、缩小图片宽度，或用 \\sloppy 允许更大字间距"),
    (r"Underfull \\hbox",
     "一行过于稀疏（不阻断编译）",
     "多为强制的换行或过短的段落，通常可忽略"),
    (r"Float too large|Too many unprocessed floats",
     "浮动体过大或积压",
     "缩小图片、改用 [H] 位置，或增删浮动体数量"),
]

FILE_LINE_ERR = re.compile(r"^(.+?\.(?:tex|sty|cls|bib|bbl|aux|def|cfg)):"
                           r"(\d+):\s*(.+)$")
BANG_ERR = re.compile(r"^!\s*(.+)$")
L_CONTEXT = re.compile(r"^l\.(\d+)\s?(.*)$")
WARN_LINE = re.compile(r"^(?:LaTeX|Package\s+\w+|Class\s+\w+)"
                       r"\s*Warning:\s*(.+?)\s*$")
WARN_LINENO = re.compile(r"on input line\s+(\d+)")
OVERFULL = re.compile(r"^(Overfull|Underfull)\s+\\[hv]box\s*"
                      r"\(([\d.]+)pt too (?:wide|high)\)"
                      r".*?(?:at lines?\s+(\d+)(?:--(\d+))?)?")


def _conventional_paths():
    """Places TeX installs itself when the user forgot to touch PATH.

    Very common on Windows: TeX Live and MiKTeX both default to not modifying
    PATH, so `which pdflatex` fails while a perfectly good engine sits on disk.
    Paths are built from environment variables rather than hardcoded, so this
    works for any user and on any drive.
    """
    guesses = []
    if os.name == "nt":
        drive = os.environ.get("SystemDrive", "C:")
        for year in ("2025", "2024", "2023", "2022"):
            for flavour in ("texlive", "TeXLive"):
                guesses.append(os.path.join(drive + os.sep, flavour, year,
                                            "bin", "windows"))
        local = os.environ.get("LOCALAPPDATA")
        if local:
            guesses.append(os.path.join(local, "Programs", "MiKTeX", "miktex",
                                        "bin", "x64"))
    guesses.extend(["/usr/local/texlive/2024/bin/x86_64-linux",
                    "/usr/local/texlive/2023/bin/x86_64-linux",
                    "/Library/TeX/texbin"])
    return [g for g in guesses if os.path.isdir(g)]


def detect_engines():
    found = []
    search = [None] + _conventional_paths()
    for name in ENGINES:
        path = shutil.which(name)
        if not path:
            for directory in search[1:]:
                for candidate in (name, name + ".exe"):
                    full = os.path.join(directory, candidate)
                    if os.path.exists(full):
                        path = full
                        break
                if path:
                    break
        if not path:
            continue
        version = ""
        try:
            out = subprocess.run([path, "--version"], capture_output=True,
                                 timeout=20, text=True,
                                 errors="replace")
            first = (out.stdout or out.stderr or "").strip().splitlines()
            version = first[0] if first else ""
        except (OSError, subprocess.SubprocessError):
            version = "unknown"
        found.append({"name": name, "path": path, "version": version})
    return found


def explain(message):
    """Map a TeX message to (root cause, fix)."""
    for pattern, cause, fix in ROOT_CAUSE:
        if re.search(pattern, message, re.I):
            return cause, fix
    return ("未在已知症状表中匹配到；需结合上下文判断",
            "看该错误上方最近的 \\begin / 命令，通常真正的错因在前面几行")


def plan_rounds(scan, ref_info):
    """How many runs the document needs, and why each one is needed."""
    commands = [c["name"] for c in scan["commands"]]
    text = scan["source"].text
    cite_cmds = [c for c in scan["commands"] if c["name"] in
                 ("cite", "citep", "citet", "parencite", "textcite")]
    has_bibtex = ("bibliography" in commands)
    has_biblatex = ("addbibresource" in commands or "printbibliography" in commands)
    has_biber = bool(re.search(r"\\usepackage\s*(\[[^\]]*\])?\{biblatex\}", text))
    needs_aux = bool(ref_info["labels"] or ref_info["cites"]
                     or "tableofcontents" in commands
                     or "listoffigures" in commands
                     or "listoftables" in commands)
    longtable = bool(re.search(r"\\begin\{longtable\}", text))

    steps = []
    reasons = []

    def add(tool, why):
        steps.append({"step": len(steps) + 1, "tool": tool, "why": why})

    if has_bibtex and cite_cmds:
        reasons.append("使用 BibTeX：共需 4 次引擎调用才能把文献排进去")
        add("latex", "第 1 轮：写出 .aux（含 \\citation 与 \\bibdata），"
                     "供 bibtex 读取；此时所有 \\cite 都还是 [?]")
        add("bibtex", "读 .aux 与 .bib，写出 .bbl。这一步不跑，"
                      "文献永远是 [?]")
        add("latex", "读 .bbl 排出文献表，同时把文献序号写回 .aux")
        add("latex", "上一轮文献序号变化会改变 \\cite 的显示，需再跑一轮收敛")
    elif has_biblatex and has_biber:
        reasons.append("使用 biblatex+biber：共需 4 次工具调用")
        add("latex", "第 1 轮：写出 .bcf，供 biber 读取")
        add("biber", "读 .bcf 与 .bib，写出 .bbl")
        add("latex", "读 .bbl 排出文献表")
        add("latex", "收敛文献序号与页码")
    elif needs_aux:
        reasons.append("有交叉引用/目录：至少 2 轮才能把 ?? 换成正确编号")
        add("latex", "第 1 轮：写出 .aux/.toc/.lof，此时 \\ref 全为 ??")
        add("latex", "第 2 轮：读回 .aux，把 \\ref 换成真实编号")
        if longtable:
            reasons.append("longtable 的列宽跨轮才稳定，需第 3 轮")
            add("latex", "第 3 轮：longtable 宽度收敛")
    else:
        reasons.append("无交叉引用、无目录、无文献：1 轮即可出成品")
        add("latex", "第 1 轮：直接出成品")

    return {
        "planned_runs": len(steps),
        "steps": steps,
        "reasons": reasons,
        "convergence": ("连续两轮 .aux 内容相同即收敛；"
                        "日志中不再出现 'Rerun to get cross-references right' "
                        "或 'Label(s) may have changed' 也是收敛信号"),
    }


def parse_log(text, main_name=""):
    """Extract every error and warning, not just the first."""
    lines = text.splitlines()
    errors, warnings, overfull = [], [], []
    i = 0
    while i < len(lines):
        line = lines[i]
        match = FILE_LINE_ERR.match(line.strip())
        if match:
            msg = match.group(3).strip()
            if msg and not msg.startswith("LaTeX Warning"):
                cause, fix = explain(msg)
                errors.append({
                    "file": os.path.basename(match.group(1)),
                    "line": int(match.group(2)),
                    "message": msg,
                    "context": _context(lines, i),
                    "root_cause": cause,
                    "fix": fix,
                })
            i += 1
            continue
        match = BANG_ERR.match(line)
        if match:
            msg = match.group(1).strip()
            lineno = None
            ctx = ""
            for k in range(i + 1, min(i + 8, len(lines))):
                lm = L_CONTEXT.match(lines[k])
                if lm:
                    lineno = int(lm.group(1))
                    ctx = lm.group(2)
                    break
            cause, fix = explain(msg)
            errors.append({"file": main_name, "line": lineno,
                           "message": msg, "context": ctx,
                           "root_cause": cause, "fix": fix})
            i += 1
            continue
        match = WARN_LINE.match(line.strip())
        if match:
            msg = match.group(1).strip()
            # The line number is not at the end of the message: real warnings
            # read "Reference `x' on page 1 undefined on input line 30."
            found = WARN_LINENO.search(msg)
            line_no = int(found.group(1)) if found else None
            cause, fix = explain(msg)
            warnings.append({"file": main_name, "line": line_no,
                             "message": msg, "root_cause": cause, "fix": fix})
            i += 1
            continue
        match = OVERFULL.match(line.strip())
        if match:
            overfull.append({
                "kind": match.group(1),
                "pt": float(match.group(2)),
                "line_from": int(match.group(3)) if match.group(3) else None,
                "line_to": int(match.group(4)) if match.group(4) else None,
            })
        i += 1
    return {"errors": errors, "warnings": warnings, "overfull": overfull}


def _context(lines, index):
    for k in range(index + 1, min(index + 4, len(lines))):
        if lines[k].strip():
            return lines[k].strip()
    return ""


def aux_fingerprint(aux_path):
    """Convergence is decided by this, not by counting runs."""
    try:
        with open(aux_path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest()[:16]


def run_live(tex_path, engine, out_dir, max_runs=4, timeout=180):
    """Run the engine up to `max_runs` times, stopping when .aux stops changing.

    `engine["prefix"]` is prepended to the argument list. Real installations
    need it more often than it looks: ConTeXt runs as `mtxrun --script
    context`, TeX Live's `latexmk` may be wrapped by a shim, and CI images
    often expose an engine only through a launcher. It also makes the runner
    testable without a TeX installation, which matters because an untested
    compile path is indistinguishable from one that does not work.
    """
    tex_path = os.path.abspath(tex_path)
    work = os.path.abspath(out_dir)
    if not os.path.isdir(work):
        os.makedirs(work)
    base = os.path.splitext(os.path.basename(tex_path))[0]
    aux = os.path.join(work, base + ".aux")
    cmd = ([engine["path"]] + list(engine.get("prefix") or [])
           + ["-interaction=nonstopmode", "-file-line-error",
              "-no-shell-escape", "-output-directory", work,
              os.path.basename(tex_path)])
    runs = []
    previous = None
    converged = False
    for index in range(1, max_runs + 1):
        try:
            proc = subprocess.run(cmd, cwd=os.path.dirname(tex_path),
                                  capture_output=True, timeout=timeout,
                                  text=True, errors="replace")
            code = proc.returncode
            out = (proc.stdout or "") + (proc.stderr or "")
        except subprocess.TimeoutExpired:
            runs.append({"run": index, "exit": "timeout", "cmd": " ".join(cmd)})
            break
        except OSError as exc:
            return {"mode": "live", "engine": engine, "runs": runs,
                    "error": "无法启动 %s：%s" % (engine["name"], exc),
                    "converged": False}
        fingerprint = aux_fingerprint(aux)
        runs.append({"run": index, "exit": code, "aux": fingerprint,
                     "cmd": " ".join(cmd), "stdout_tail": out[-1200:]})
        if code != 0 and index == 1:
            # a hard failure at run 1 will not be fixed by running again
            break
        if fingerprint is not None and fingerprint == previous:
            converged = True
            break
        previous = fingerprint
    log_path = os.path.join(work, base + ".log")
    log_text = ""
    if os.path.exists(log_path):
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            log_text = fh.read()
    return {"mode": "live", "engine": engine, "runs": runs,
            "converged": converged, "log": log_text,
            "parsed": parse_log(log_text, os.path.basename(tex_path))}


def run_static(scan, ref_info):
    """What we can say without an engine, and what we refuse to claim."""
    plan = plan_rounds(scan, ref_info)
    return {
        "mode": "static",
        "engine": None,
        "planned": plan,
        "converged": None,
        "evidence": "static",
        "would_add": [
            "真实 .log 中的全部 ! 错误及其 l.<行号> 上下文",
            "Overfull/Underfull 的精确磅数与行区间",
            "宏包与字体的实际版本（\\listfiles 输出）",
            "每轮 .aux 的哈希，用于判定是否收敛",
            "实际产物 .pdf 及其哈希",
        ],
    }
