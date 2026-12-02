"""Package audit: would this skill install and run on someone else's machine?

Checks are deliberately mechanical, because the failures that break a
submission are mechanical: a stray non-UTF-8 file, a symlink, a payload over
the size limit, a script that does not compile, a leaked local path or token,
a SKILL.md whose frontmatter cannot be parsed.

    python audit.py --package .          # audit the folder containing SKILL.md
    python audit.py --package . --json

Exit code 0 only when every check passes.
"""

import argparse
import io
import json
import os
import py_compile
import re
import sys
import tempfile

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
TEXT_EXT = (".md", ".py", ".yaml", ".yml", ".txt", ".csv", ".tsv", ".json",
            ".jsonl", ".tex", ".bib", ".cfg", ".toml")
SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode", ".pytest_cache"}

SECRET_PATTERNS = [
    (r"asp_[0-9a-f]{20,}", "playground api key"),
    (r"sk-[A-Za-z0-9]{20,}", "openai-style key"),
    (r"gh[pousr]_[A-Za-z0-9]{20,}", "github token"),
    (r"AKIA[0-9A-Z]{16}", "aws key"),
]
LOCAL_PATH = re.compile(r"[A-Za-z]:\\\\?Users\\\\?|/Users/[a-z]|Administrator")


def walk(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            out.append(os.path.join(dirpath, name))
    return sorted(out)


def read_text(path):
    with io.open(path, "r", encoding="utf-8", errors="strict") as fh:
        return fh.read()


def check_frontmatter(skill_md):
    problems = []
    text = read_text(skill_md)
    if not text.startswith("---"):
        return ["SKILL.md 缺少 YAML frontmatter"], {}
    end = text.find("\n---", 3)
    if end < 0:
        return ["frontmatter 未闭合"], {}
    block = text[3:end]
    meta = {}
    for line in block.splitlines():
        if ":" in line and not line.strip().startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    for key in ("name", "description"):
        if not meta.get(key):
            problems.append("frontmatter 缺少 %s" % key)
    name = meta.get("name", "")
    if name and not re.match(r"^[a-z0-9][a-z0-9-]{1,62}$", name):
        problems.append("name 应为小写连字符：%s" % name)
    if len(meta.get("description", "")) < 40:
        problems.append("description 过短，无法让 Agent 判断何时使用")
    return problems, meta


def audit(root):
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    files = walk(root)
    text_files = [f for f in files if f.lower().endswith(TEXT_EXT)]
    total = sum(os.path.getsize(f) for f in files)

    add("file_count", len(text_files) <= MAX_FILES,
        "%d text files (limit %d)" % (len(text_files), MAX_FILES))
    big = [(os.path.relpath(f, root), os.path.getsize(f)) for f in files
           if os.path.getsize(f) > MAX_FILE_BYTES]
    add("file_size", not big, "oversized: %s" % big[:3])
    add("total_size", total <= MAX_TOTAL_BYTES,
        "%.1f KB (limit %d KB)" % (total / 1024.0, MAX_TOTAL_BYTES // 1024))

    links = [os.path.relpath(f, root) for f in files if os.path.islink(f)]
    add("no_symlinks", not links, str(links[:3]))

    bad_utf8 = []
    for f in text_files:
        try:
            read_text(f)
        except UnicodeDecodeError as exc:
            bad_utf8.append("%s: %s" % (os.path.relpath(f, root), exc.reason))
    add("utf8_text", not bad_utf8, str(bad_utf8[:3]))

    skill_md = os.path.join(root, "SKILL.md")
    if not os.path.exists(skill_md):
        add("skill_md", False, "SKILL.md missing")
        meta = {}
    else:
        problems, meta = check_frontmatter(skill_md)
        add("skill_md", not problems, "; ".join(problems))

    py_files = [f for f in files if f.endswith(".py")]
    broken = []
    tmp = tempfile.mkdtemp(prefix="audit-pyc-")
    for f in py_files:
        try:
            py_compile.compile(f, cfile=os.path.join(tmp, "x.pyc"),
                               doraise=True)
        except py_compile.PyCompileError as exc:
            broken.append("%s: %s" % (os.path.relpath(f, root),
                                      str(exc).splitlines()[-1][:80]))
    add("scripts_compile", not broken, str(broken[:2]))

    leaks = []
    secrets = []
    for f in text_files:
        try:
            text = read_text(f)
        except UnicodeDecodeError:
            continue
        rel = os.path.relpath(f, root)
        if os.path.basename(rel) in ("audit.py", "negative_test.py", "selftest.py"):
            # the audit itself names the patterns it looks for
            text = LOCAL_PATH.sub("", text)
        if LOCAL_PATH.search(text):
            leaks.append(rel)
        for pattern, label in SECRET_PATTERNS:
            if re.search(pattern, text):
                secrets.append("%s: %s" % (rel, label))
    add("no_local_paths", not leaks, str(leaks[:4]))
    add("no_secrets", not secrets, str(secrets[:3]))

    docs = [f for f in text_files if f.endswith(".md")]
    add("has_readme", any(os.path.basename(f).lower() == "readme.md"
                          for f in docs), "%d markdown files" % len(docs))
    refs = [f for f in docs if os.sep + "references" + os.sep in f]
    add("has_references", len(refs) >= 3, "%d reference files" % len(refs))

    example = [f for f in docs if os.path.basename(f) == "example.md"]
    if example:
        text = read_text(example[0])
        labelled = ("示例" in text[:400] or "sample" in text[:400].lower())
        add("example_labelled", labelled,
            "example.md declares itself a sample" if labelled
            else "example.md must say it is a sample")
    else:
        add("example_labelled", True, "no example.md")

    entry = os.path.join(root, "scripts", "harness_entry.py")
    add("entry_point", os.path.exists(entry), "scripts/harness_entry.py")

    return {"ok": all(c["ok"] for c in checks), "checks": checks,
            "files": len(files), "text_files": len(text_files),
            "total_kb": round(total / 1024.0, 1), "name": meta.get("name", "")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="audit the skill package")
    ap.add_argument("--package", default=".")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.package)
    if not os.path.isdir(root):
        sys.stderr.write("not a directory: %s\n" % root)
        return 2
    report = audit(root)
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    else:
        sys.stdout.write("audit: %s  %s\n" % (
            "PASS" if report["ok"] else "FAIL",
            "%s files (%d text) %.1f KB" % (report["files"],
                                            report["text_files"],
                                            report["total_kb"])))
        for c in report["checks"]:
            sys.stdout.write("  [%s] %-18s %s\n"
                             % ("ok  " if c["ok"] else "FAIL", c["name"],
                                c["detail"]))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
