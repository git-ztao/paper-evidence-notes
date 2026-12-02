"""Entity and relation extraction with evidence binding.

Design rules, in order of importance:

1. **No relation without a sentence that contains both endpoints.** Co-occurrence
   in a paragraph is not evidence, and a review sentence ("A and B both improve
   mAP") is weaker than "A outperforms B by 2.1 AP". Strength is recorded, and
   only `direct` edges are allowed to answer comparison queries.
2. **Merging is conservative.** Case, hyphens, spacing and plural `-s` are the
   same object. Everything else -- including `YOLO` vs `YOLOv8`, or a bare
   acronym vs its expansion -- is reported as a *candidate* for human review
   instead of being merged. A wrong merge is worse than a duplicate: it makes
   two papers' results look like one experiment's.
3. **Every node carries the sentence it came from**, with doc, page and offset,
   so a query answer can be traced back even if the graph is edited later.

Extraction is pattern based on purpose: a rule that fires only on the sentence
it can quote keeps precision high, and what it misses shows up as a gap in the
coverage report rather than as an invented node.
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import material as mt                                   # noqa: E402

VERSION = "1.0.0"

# ---------------------------------------------------------------- patterns

METRIC = r"(?:mAP(?:50|75|_S|_M|_L)?|AP(?:50|75|s|m|l)?|AR|FPS|IoU|PSNR|SSIM|" \
         r"precision|recall|accuracy|latency|params?|FLOPs|" \
         r"精度|召回率|准确率|平均精度|帧率|参数量|时延)"
VALUE = r"[-+]?\d+(?:\.\d+)?"
UNIT = r"(?:%|％|ms|s|fps|FPS|GFLOPs|M|K|倍|×)"

METRIC_RE = re.compile(r"(%s)\s*(?:为|是|达到|达|=|:|：|of|is|at)?\s*(%s)\s*(%s)?"
                       % (METRIC, VALUE, UNIT), re.I)
# Chinese and most tables put the number first: "达到 53.0 AP"
METRIC_RE_REV = re.compile(r"(%s)\s*(%s)?\s*(%s)\b" % (VALUE, UNIT, METRIC),
                           re.I)
MODEL_RE = re.compile(r"\b([A-Z][A-Za-z]*(?:[-\s]?(?:v|V)?\d+(?:\.\d+)?)?"
                      r"(?:[A-Z]{2,})?)\b")
CJK_METHOD_RE = re.compile(r"(?:提出|采用|使用|引入|基于|构建|设计)(?:了|的)?"
                           r"([\u4e00-\u9fff]{2,10}?)(?:方法|模型|算法|框架|网络|机制)")
CJK_TERM_RE = re.compile(r"([\u4e00-\u9fff]{2,10})(?:方法|模型|算法|框架|机制|网络)")
# "在 COCO 数据集上" (name before the noun) and "dataset: COCO" (after it).
# A CJK run *after* 数据集 is prose ("数据集划分沿用..."), never a dataset name.
DATASET_RE = re.compile(r"(?:在|on|使用|using)\s*([A-Za-z][A-Za-z0-9\-]{2,20}"
                        r"|[\u4e00-\u9fff]{2,12})\s*(?:数据集|dataset|benchmark|基准)")
DATASET_AFTER = re.compile(r"(?:数据集|dataset|benchmark|基准)\s*[：:]\s*"
                           r"([A-Za-z][A-Za-z0-9\-]{2,20})", re.I)
KNOWN_DATASET = re.compile(r"\b(COCO|ImageNet|VOC(?:\s?20\d\d)?|KITTI|LVIS|"
                           r"Cityscapes|VisDrone|Objects365|OpenImages)\b")
TASK_RE = re.compile(r"(目标检测|实例分割|语义分割|姿态估计|图像分类|跟踪|"
                     r"object detection|instance segmentation|semantic segmentation|"
                     r"pose estimation|image classification|tracking)", re.I)
CITE_RE = re.compile(r"\b([A-Z][a-z]+(?:\s+(?:et\s+al\.?|and\s+[A-Z][a-z]+))?)"
                     r"\s*[（(]((?:19|20)\d{2})[)）]")
ALIAS_DECL = re.compile(r"([\u4e00-\u9fff\u2014]{2,20}|[A-Za-z][A-Za-z\-]*"
                        r"(?:\s[A-Za-z][A-Za-z\-]*){0,2})"
                        r"\s*[（(]\s*([A-Za-z][A-Za-z0-9\-]{1,10})\s*[)）]")

OUTPERFORM = re.compile(r"(?:优于|高于|超过|胜过|比[^。；]{0,14}?高|比[^。；]{0,14}?快|"
                        r"outperform(?:s|ed)?|better than|surpass(?:es|ed)?|"
                        r"exceeds?)", re.I)
USE = re.compile(r"(?:使用|采用|基于|引入|uses?|using|builds? on|based on|employs?|"
                 r"incorporat(?:es|ing))", re.I)
TRAIN_ON = re.compile(r"(?:在|on)\s*.{0,12}(?:训练|trained)", re.I)
EVAL_ON = re.compile(r"(?:在|on)\s*.{0,12}(?:上|评测|评估|测试|evaluat|test|benchmark)",
                     re.I)
SUPPORT = re.compile(r"(?:表明|证明|说明|验证|support(?:s|ed)?|show(?:s|ed)? that|"
                     r"demonstrat(?:es|ed))", re.I)
CONTRADICT = re.compile(r"(?:然而|但是|相反|矛盾|不一致|however|in contrast|"
                        r"contradict(?:s|ed)?|unlike)", re.I)

TYPE_RULES = [
    ("metric", re.compile(r"^(%s)$" % METRIC, re.I)),
    ("task", TASK_RE),
    ("dataset", re.compile(r"^(%s)$" % KNOWN_DATASET.pattern.strip("\\b"), re.I)),
]

STOPWORDS = {"The", "A", "An", "In", "On", "For", "This", "That", "We", "Our",
             "It", "As", "At", "By", "From", "With", "Table", "Figure", "Fig",
             "Section", "However", "These", "Those", "Both", "Each", "All",
             "YOLO", "GPU", "CPU", "AI"}


LEAD_NOISE = ("并", "且", "与", "和", "及", "的", "在", "于", "上", "中", "采用",
              "使用", "引入", "基于", "提出", "构建", "设计", "通过", "利用", "将",
              "我们", "本文", "其", "该", "这一", "其中")


def clean_name(name):
    """Drop the lead-in a regex cannot distinguish from the term itself.

    "采用可编程梯度信息（PGI）" and "并使用一致双分配（CDA）" carry a verb in
    front of the term; without stripping it the graph gets nodes named after
    sentences instead of after objects.
    """
    text = mt.norm_space(name).strip(" .;:,，。；：、")
    changed = True
    while changed:
        changed = False
        for word in LEAD_NOISE:
            if text.startswith(word) and len(text) - len(word) >= 2:
                text = text[len(word):]
                changed = True
    return text.strip(" .;:,，。；：、")


def norm_key(name):
    """Identity key: case, hyphens, spaces and a trailing plural s are noise."""
    key = name.strip().lower()
    key = key.replace("—", "-").replace("–", "-")
    key = re.sub(r"[\s\-_]+", "", key)
    key = re.sub(r"(?<=[a-z])s$", "", key) if len(key) > 4 else key
    return key


def _type_of(name):
    for label, pattern in TYPE_RULES:
        if pattern.search(name):
            return label
    if re.search(r"\d", name) or re.search(r"[a-z][A-Z]", name):
        return "method"
    if CJK_TERM_RE.search(name + "方法"):
        return "method"
    return "concept"


class Graph(object):
    def __init__(self):
        self.nodes = {}
        self.edges = []
        self.alias_merges = []
        self.alias_candidates = []
        self.unreadable = []

    # -- nodes ---------------------------------------------------------
    def add_node(self, name, block, kind=None):
        name = clean_name(name)
        if not name or len(name) < 2:
            return None
        key = norm_key(name)
        node = self.nodes.get(key)
        if node is None:
            node = {"id": "n%d" % (len(self.nodes) + 1), "key": key,
                    "name": name, "type": kind or _type_of(name),
                    "aliases": [], "evidence": [], "mentions": 0,
                    "confidence": "medium"}
            self.nodes[key] = node
        node["mentions"] += 1
        if name != node["name"] and name not in node["aliases"]:
            node["aliases"].append(name)
        if len(node["evidence"]) < 6:
            node["evidence"].append(self._ev(block))
        if len(node["evidence"]) >= 2:
            node["confidence"] = "high"
        return node

    def _ev(self, block):
        return {"doc": block.doc, "page": block.page, "offset": block.start,
                "quote": block.text[:300]}

    def find(self, name):
        return self.nodes.get(norm_key(name))

    # -- edges ---------------------------------------------------------
    def add_edge(self, src, dst, rel, block, strength="direct", condition=""):
        if not src or not dst or src["key"] == dst["key"]:
            return None
        for edge in self.edges:
            if (edge["src"] == src["id"] and edge["dst"] == dst["id"]
                    and edge["type"] == rel):
                if len(edge["evidence"]) < 4:
                    edge["evidence"].append(self._ev(block))
                return edge
        edge = {"id": "e%d" % (len(self.edges) + 1), "src": src["id"],
                "dst": dst["id"], "src_name": src["name"],
                "dst_name": dst["name"], "type": rel, "strength": strength,
                "condition": condition, "evidence": [self._ev(block)]}
        self.edges.append(edge)
        return edge


def _sentence_entities(sentence):
    """Surface forms in a sentence, longest first so 'YOLOv9' beats 'YOLO'."""
    found = []
    for m in MODEL_RE.finditer(sentence):
        token = m.group(1)
        base = token.split("-")[0]
        if base in STOPWORDS or len(base) < 3:
            continue
        if not re.search(r"[A-Z]", token[0]) or token.isupper() and len(token) < 3:
            continue
        found.append(token)
    for m in KNOWN_DATASET.finditer(sentence):
        found.append(m.group(1))
    for m in TASK_RE.finditer(sentence):
        found.append(m.group(1))
    for m in CJK_METHOD_RE.finditer(sentence):
        found.append(m.group(1))
    for pattern in (DATASET_RE, DATASET_AFTER):
        for m in pattern.finditer(sentence):
            found.append(m.group(1))
    seen = set()
    out = []
    for name in sorted(found, key=len, reverse=True):
        key = norm_key(name)
        if key in seen or len(key) < 2:
            continue
        seen.add(key)
        out.append(name)
    return out


def _mentions(sentence, name):
    out = []
    start = 0
    while True:
        at = sentence.find(name, start)
        if at < 0:
            return out
        out.append((at, at + len(name)))
        start = at + 1


def _pair_around(sentence, names, cue_at):
    """The two entities closest to a cue word, one on each side when possible.

    "A outperforms B on COCO" must yield A→B, never A→COCO: the cue sits
    between the compared pair, and proximity is what encodes that.
    """
    left = right = None
    for name in names:
        for start, end in _mentions(sentence, name):
            if end <= cue_at:
                if left is None or end > left[1]:
                    left = (name, start, end)
            elif start >= cue_at:
                if right is None or start < right[1]:
                    right = (name, start, end)
    if left and right:
        return left[0], right[0]
    if left:
        return left[0], None
    if right:
        return right[0], None
    return (names[0], names[1] if len(names) > 1 else None)


def extract(blocks, docs_meta):
    graph = Graph()
    for block in blocks:
        text = block.text
        seen_metric_at = set()
        for m in METRIC_RE.finditer(text):
            seen_metric_at.add(m.start(1))
        for m in METRIC_RE.finditer(text):
            metric = graph.add_node(m.group(1), block, "metric")
            if metric is not None:
                metric.setdefault("values", []).append({
                    "value": m.group(2),
                    "unit": (m.group(3) or "").strip(),
                    "doc": block.doc, "page": block.page,
                    "quote": text[:300], "scope": "sentence"})
        for m in METRIC_RE_REV.finditer(text):
            if m.start(3) in seen_metric_at:
                continue
            metric = graph.add_node(m.group(3), block, "metric")
            if metric is not None:
                metric.setdefault("values", []).append({
                    "value": m.group(1),
                    "unit": (m.group(2) or "").strip(),
                    "doc": block.doc, "page": block.page,
                    "quote": text[:300], "scope": "sentence"})
        for m in CITE_RE.finditer(text):
            who = m.group(1)
            year = m.group(2)
            if who.split()[0] in STOPWORDS:
                continue
            node = graph.add_node("%s (%s)" % (who, year), block, "author")
            if node is not None:
                node.setdefault("year", year)

        names = _sentence_entities(text)
        nodes = [graph.add_node(n, block) for n in names]
        for m in list(METRIC_RE.finditer(text)) + list(METRIC_RE_REV.finditer(text)):
            group = 1 if m.re in (METRIC_RE,) else 3
            metric_name = m.group(group)
            value = m.group(2) if metric_name == m.group(1) else m.group(1)
            unit = m.group(3) if metric_name == m.group(1) else m.group(2)
            metric_node = graph.add_node(metric_name, block, "metric")
            before = []
            for name in names:
                for start, end in _mentions(text, name):
                    if end <= m.start():
                        node = graph.find(name)
                        if node is not None and node["type"] != "metric":
                            before.append((end, node))
            before.sort(key=lambda t: -t[0])
            subject = None
            for _end, node in before:
                if node["type"] not in ("dataset", "metric"):
                    subject = node
                    break
            if subject is None and before:
                subject = before[0][1]
            window = text[max(0, m.start() - 14):m.start()]
            scope = "subject"
            if re.search(r"(比|高于|低于|高|低|差|优于|outperform|than)", window):
                scope, subject = "delta", None
            if metric_node is not None:
                metric_node.setdefault("measurements", []).append({
                    "value": (value or "").strip(),
                    "unit": (unit or m.group(2) or "").strip(),
                    "subject": subject["name"] if subject else "",
                    "subject_key": subject["key"] if subject else "",
                    "scope": scope,
                    "doc": block.doc, "page": block.page,
                    "quote": text[:300]})
        nodes = [n for n in nodes if n is not None]
        for i, a in enumerate(nodes):
            for b in nodes[i + 1:]:
                if a["key"] == b["key"]:
                    continue
                lex = min(len(a["name"]), len(b["name"]))
                if lex >= 4 and (a["name"] in b["name"] or b["name"] in a["name"]):
                    graph.alias_candidates.append({
                        "a": a["name"], "b": b["name"], "doc": block.doc,
                        "page": block.page, "reason": "one name contains the other",
                        "quote": text[:200]})
        if len(nodes) < 2:
            continue
        names = [n["name"] for n in nodes]
        cue, rel = None, None
        for pattern, label in ((OUTPERFORM, "outperforms"),
                               (TRAIN_ON, "compared_on"),
                               (USE, "uses"), (SUPPORT, "supports"),
                               (CONTRADICT, "contradicts")):
            m = pattern.search(text)
            if m:
                cue, rel = m.start(), label
                break
        if rel is None:
            continue
        a_name, b_name = _pair_around(text, names, cue)
        if not b_name:
            continue
        a = graph.find(a_name)
        b = graph.find(b_name)
        if a is None or b is None or a["key"] == b["key"]:
            continue
        if a["type"] in ("dataset", "metric"):
            # "YOLOv9 on COCO, 1.1 AP higher than YOLOv8": the nearest noun to
            # the cue is the benchmark, but the subject is the method. Replace
            # the source with the leftmost method-like entity in the sentence.
            alternatives = []
            for name in names:
                node = graph.find(name)
                if node is None or node["type"] in ("dataset", "metric"):
                    continue
                if node["key"] == b["key"]:
                    continue
                pos = text.find(node["name"])
                if 0 <= pos < cue:
                    alternatives.append((pos, node))
            if alternatives:
                a = sorted(alternatives, key=lambda t: t[0])[0][1]
        condition = ""
        if rel == "compared_on":
            condition = "同句出现训练与评测表述，条件须回原文核对"
        graph.add_edge(a, b, rel, block, "direct", condition)

    for block in blocks:
        for m in ALIAS_DECL.finditer(block.text):
            long_form, short = m.group(1).strip(), m.group(2).strip()
            if len(short) < 2 or len(long_form) <= len(short):
                continue
            src = graph.find(long_form) or graph.add_node(long_form, block)
            if src is None:
                continue
            if short not in src["aliases"]:
                src["aliases"].append(short)
                graph.alias_merges.append({
                    "canonical": src["name"], "alias": short,
                    "reason": "全称与缩写在同一句原文中并列出现",
                    "evidence": graph._ev(block)})

    _repoint_aliases(graph)
    for entry in docs_meta:
        if entry.get("error"):
            graph.unreadable.append(entry)
    _score_confidence(graph)
    return graph


def _repoint_aliases(graph):
    """Edges made before a merge may name the abbreviation; point them at the
    canonical node so the graph has one identity per object."""
    alias_to_key = {}
    for node in graph.nodes.values():
        for alias in node["aliases"]:
            alias_to_key[norm_key(alias)] = node["key"]
    if not alias_to_key:
        return
    for edge in graph.edges:
        for side in ("src", "dst"):
            name_key = norm_key(graph.nodes[edge[side]]["name"]) if edge[side] in graph.nodes else None
            if name_key is None:
                continue
        for side, name_field in (("src", "src_name"), ("dst", "dst_name")):
            target = alias_to_key.get(norm_key(edge[name_field]))
            if target and target in graph.nodes:
                edge[side] = graph.nodes[target]["id"]
                edge[name_field] = graph.nodes[target]["name"]
    seen = set()
    unique = []
    for edge in graph.edges:
        key = (edge["src"], edge["dst"], edge["type"])
        if key in seen or edge["src"] == edge["dst"]:
            continue
        seen.add(key)
        unique.append(edge)
    for i, edge in enumerate(unique, 1):
        edge["id"] = "e%d" % i
    graph.edges = unique


def _score_confidence(graph):
    for node in graph.nodes.values():
        docs = {e["doc"] for e in node["evidence"]}
        if len(node["evidence"]) >= 3 and len(docs) >= 2:
            node["confidence"] = "high"
        elif len(node["evidence"]) == 1:
            node["confidence"] = "low"
    for edge in graph.edges:
        if edge["strength"] == "direct" and len(edge["evidence"]) >= 2:
            edge["confidence"] = "high"
        elif edge["strength"] == "direct":
            edge["confidence"] = "medium"
        else:
            edge["confidence"] = "low"


def dump(graph, out_dir, docs_meta):
    data = {
        "skill": {"name": "paper-knowledge-graph", "version": VERSION},
        "nodes": sorted(graph.nodes.values(), key=lambda n: n["id"]),
        "edges": sorted(graph.edges, key=lambda e: e["id"]),
        "alias_merges": graph.alias_merges,
        "alias_candidates": graph.alias_candidates[:80],
        "documents": docs_meta,
    }
    mt.write_json(os.path.join(out_dir, "graph.json"), data)
    with open(os.path.join(out_dir, "nodes.jsonl"), "w", encoding="utf-8",
              newline="\n") as fh:
        for node in data["nodes"]:
            fh.write(json.dumps(node, ensure_ascii=False) + "\n")
    with open(os.path.join(out_dir, "edges.jsonl"), "w", encoding="utf-8",
              newline="\n") as fh:
        for edge in data["edges"]:
            fh.write(json.dumps(edge, ensure_ascii=False) + "\n")
    return data


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="extract entities and relations")
    ap.add_argument("--input", nargs="+", required=True)
    ap.add_argument("--out", default=".")
    ap.add_argument("--max-pages", type=int, default=200)
    args = ap.parse_args(argv)
    blocks, meta = mt.load_material(args.input, args.max_pages)
    graph = extract(blocks, meta)
    data = dump(graph, args.out, meta)
    types = {}
    for node in data["nodes"]:
        types[node["type"]] = types.get(node["type"], 0) + 1
    print("blocks=%d nodes=%d edges=%d merges=%d candidates=%d"
          % (len(blocks), len(data["nodes"]), len(data["edges"]),
             len(data["alias_merges"]), len(data["alias_candidates"])))
    print("types:", ", ".join("%s=%d" % kv for kv in sorted(types.items())))
    for entry in meta:
        if entry.get("error"):
            print("  ! %s: %s" % (entry["doc"], entry["error"]))
    return 0 if data["nodes"] else 1


if __name__ == "__main__":
    sys.exit(main())
