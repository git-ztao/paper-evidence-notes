"""Collect the fact base a methods section must be written from.

A methods paragraph fails in one of two ways: it invents a number, or it omits
one the reader needs to reproduce the run. Both are decided against a fact
base, so the fact base has to carry provenance for every value: file and line.
Nothing here guesses a value; a field that cannot be found is absent, and the
gap report says so.

Supported inputs: YAML-ish key: value, JSON, CSV/TSV, logs (k=v, k: v),
Markdown notes, and free text lines of the form `key = value unit`.
"""

import argparse
import csv
import io
import json
import os
import re
import sys

VERSION = "1.0.0"

NUM = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
UNIT = (r"%|ms|us|ns|s|min|h|GB|MB|KB|fps|FPS|GFLOPs|FLOPs|M|K|B|"
        r"mg/kg|mg/mL|g/L|mol/L|mM|µM|uM|℃|°C|px|mm|cm|m|kg|g|倍|×")
KV_LINE = re.compile(r"^\s*[-*]?\s*([A-Za-z_][\w .\-]{1,40}?)\s*[:=]\s*(.+?)\s*$")
BRANCH = re.compile(r"^(\s*)([A-Za-z_][\w .\-]{1,40}?)\s*:\s*$")
KV_TOKEN = re.compile(r"\b([A-Za-z_][\w.\-]{1,30})\s*[=:]\s*"
                      r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(%s)?\b" % UNIT)
MARKED = re.compile(r"(作者确认|已确认|confirmed by author|author-confirmed)", re.I)

KEYWORDS = {
    "seed": re.compile(r"(seed|random.?seed|随机种子)", re.I),
    "split": re.compile(r"(split|划分|train.?val|训练集|验证集|测试集)", re.I),
    "dataset": re.compile(r"(dataset|数据集)", re.I),
    "version": re.compile(r"(version|版本|torch|cuda|python|commit)", re.I),
    "lr": re.compile(r"(lr|learning.?rate|学习率)", re.I),
    "batch": re.compile(r"(batch.?size|批大小)", re.I),
    "epoch": re.compile(r"(epoch|轮数|iterations?|steps?)", re.I),
    "optim": re.compile(r"(optimizer|优化器|adam|sgd)", re.I),
    "metric": re.compile(r"(metric|指标|mAP|AP|accuracy|f1|psnr|iou)", re.I),
    "hw": re.compile(r"(gpu|cpu|显卡|显存|vram|a100|v100|3090|4090)", re.I),
    "command": re.compile(r"(command|命令|运行|python |bash |sh )", re.I),
}


def classify(key):
    for label, pattern in KEYWORDS.items():
        if pattern.search(key):
            return label
    return "other"


def norm_key(key):
    return re.sub(r"[\s_\-]+", "", key.strip().lower())


def split_value(raw):
    """Separate a numeric value from its unit, keeping the rest as text."""
    raw = raw.strip().strip('"').strip("'")
    m = re.match(r"^([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(%s)?\s*(.*)$" % UNIT,
                 raw)
    if not m:
        return None, "", raw
    rest = (m.group(3) or "").strip(" ,，;；")
    return float(m.group(1)), (m.group(2) or "").strip(), rest


def add(facts, key, raw, source, line, quote):
    key = key.strip()
    if not key:
        return
    value, unit, rest = split_value(raw)
    status = "confirmed" if MARKED.search(quote) else "from_file"
    facts.append({
        "key": key, "key_norm": norm_key(key), "category": classify(key),
        "raw": raw.strip(), "value": value, "unit": unit, "text": rest,
        "source": {"file": source, "line": line}, "quote": quote.strip()[:240],
        "status": status,
    })


def read_yaml_like(path, rel, facts):
    with io.open(path, encoding="utf-8-sig", errors="replace") as fh:
        prefix = []
        for no, line in enumerate(fh, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            branch = BRANCH.match(line.rstrip())
            if branch:
                indent = len(branch.group(1))
                depth = indent // 2
                prefix = prefix[:depth]
                prefix.append(branch.group(2).strip())
                continue
            m = KV_LINE.match(line)
            if not m:
                continue
            indent = len(line) - len(line.lstrip())
            depth = indent // 2
            prefix = prefix[:depth]
            key = m.group(1).strip()
            value = m.group(2).strip()
            if value in ("", "|", ">"):
                prefix.append(key)
                continue
            add(facts, ".".join(prefix + [key]), value, rel, no, line)


def read_json_file(path, rel, facts):
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except Exception:                                  # noqa: BLE001
        return

    def walk(node, trail):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, trail + [str(k)])
        elif isinstance(node, list) and all(isinstance(x, (int, float, str))
                                            for x in node):
            add(facts, ".".join(trail), ", ".join(str(x) for x in node),
                rel, 0, json.dumps(node, ensure_ascii=False))
        elif trail:
            add(facts, ".".join(trail), str(node), rel, 0, str(node))

    walk(data, [])


def read_csv_file(path, rel, facts):
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(2048)
        fh.seek(0)
        delim = "\t" if sample.count("\t") > sample.count(",") else ","
        for no, row in enumerate(csv.DictReader(fh, delimiter=delim), 2):
            cells = {k: (v or "").strip() for k, v in row.items() if k}
            if not cells:
                continue
            name = cells.get("key") or cells.get("参数") or cells.get("name")
            value = cells.get("value") or cells.get("取值") or cells.get("值")
            unit = cells.get("unit") or cells.get("单位") or ""
            if name and value is not None:
                add(facts, name, (value + " " + unit).strip(), rel, no,
                    ", ".join("%s=%s" % (k, v) for k, v in cells.items()))
            else:
                for k, v in cells.items():
                    add(facts, k, v, rel, no,
                        ", ".join("%s=%s" % (kk, vv) for kk, vv in cells.items()))


def read_text_file(path, rel, facts):
    with io.open(path, encoding="utf-8-sig", errors="replace") as fh:
        for no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            for m in KV_TOKEN.finditer(line):
                add(facts, m.group(1), "%s %s" % (m.group(2), m.group(3) or ""),
                    rel, no, line)
            m = KV_LINE.match(line)
            if m and not KV_TOKEN.search(line):
                add(facts, m.group(1), m.group(2), rel, no, line)


READERS = {
    ".yaml": read_yaml_like, ".yml": read_yaml_like, ".json": read_json_file,
    ".csv": read_csv_file, ".tsv": read_csv_file, ".log": read_text_file,
    ".md": read_text_file, ".markdown": read_text_file, ".txt": read_text_file,
    ".ini": read_text_file, ".cfg": read_text_file, ".toml": read_text_file,
}


def collect(paths):
    facts = []
    meta = []
    for path in paths:
        rel = os.path.basename(path)
        ext = os.path.splitext(path)[1].lower()
        reader = READERS.get(ext)
        entry = {"file": rel, "path": path, "kind": ext.lstrip(".")}
        if reader is None:
            entry["error"] = "unsupported input: %s" % ext
            meta.append(entry)
            continue
        before = len(facts)
        try:
            reader(path, rel, facts)
        except Exception as exc:                       # noqa: BLE001
            entry["error"] = "%s: %s" % (type(exc).__name__, exc)
        entry["facts"] = len(facts) - before
        meta.append(entry)
    return facts, meta


def gaps(facts):
    """What a methods section needs and the fact base does not have."""
    have = {f["category"] for f in facts}
    need = {"seed": "随机种子", "split": "数据划分", "dataset": "数据集",
            "version": "环境/版本", "lr": "学习率", "batch": "批大小",
            "metric": "评价指标", "hw": "硬件", "command": "运行命令"}
    return [{"missing": label, "category": cat,
             "note": "事实底稿中未找到该字段，写作时必须标为待作者确认"}
            for cat, label in need.items() if cat not in have]


def main(argv=None):
    ap = argparse.ArgumentParser(description="collect the fact base")
    ap.add_argument("--input", nargs="+", required=True)
    ap.add_argument("--out", default=".")
    args = ap.parse_args(argv)
    facts, meta = collect(args.input)
    payload = {"skill": {"name": "methods-section-writer", "version": VERSION},
               "facts": facts, "documents": meta, "gaps": gaps(facts),
               "counts": {"facts": len(facts),
                          "numeric": sum(1 for f in facts if f["value"] is not None),
                          "confirmed": sum(1 for f in facts
                                           if f["status"] == "confirmed")}}
    d = args.out
    if not os.path.isdir(d):
        os.makedirs(d)
    with io.open(os.path.join(d, "facts.json"), "w", encoding="utf-8",
                 newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print("facts=%d numeric=%d confirmed=%d gaps=%d"
          % (len(facts), payload["counts"]["numeric"],
             payload["counts"]["confirmed"], len(payload["gaps"])))
    for entry in meta:
        if entry.get("error"):
            print("  ! %s: %s" % (entry["file"], entry["error"]))
    return 0 if facts else 1


if __name__ == "__main__":
    sys.exit(main())
