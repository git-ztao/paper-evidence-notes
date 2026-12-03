"""Read-only source replay for a methods manuscript; no experiment execution."""

import hashlib
import json
import re
from pathlib import Path


NUMBER = re.compile(
    r"(?<![\w.])(?P<number>[-+]?(?:\d+(?:[.]\d+)?|[.]\d+)(?:[eE][-+]?\d+)?)(?![\w.]|[-]\d)"
    r"(?:[ \t]*(?P<unit>个百分点|%|℃|°C|µs|μs|ns|ms|s|min|GB|MB|KB|fps|px|mm|cm|mg/kg|mg/mL|mM|kg|"
    r"epochs?|runs?|trials?|轮|次|张|像素)(?![A-Za-z]))?",
    flags=re.ASCII | re.IGNORECASE,
)
TABLE_SEP = re.compile(r"^\s*\|?[\s|:-]+\|?\s*$")
LIST = re.compile(r"^(\s*)\d+[.)][ \t]+")
LOCATOR = re.compile(r"`?\[[^\]\n]+:\d+\]`?")
REF = re.compile(r"\b(?:fig(?:ure)?|table|section|eq(?:uation)?)\.?\s*\d+|(?:图|表|式)\s*\d+", re.I)
FIELDS = ("procedure", "setup", "parameters", "dataset", "comparison", "reproducibility", "limitations")
ROLES = {"support", "condition", "comparison", "boundary", "contradiction"}
PHASES = {"train", "validation", "test", "simulation", "field", "general"}
PHASE_WORD = {
    "train": r"\btrain(?:ing)?\b|训练",
    "validation": r"\bval(?:idation)?\b|验证",
    "test": r"\btest(?:ing|ed)?\b|测试",
    "simulation": r"\bsimulat(?:ion|ed)\b|模拟|仿真",
    "field": r"\bfield\b|实地",
}
ALIASES = {
    "seed": r"\b(?:seed|random[_ -]?seed)\b|随机种子",
    "batch": r"\bbatch(?:[_ -]?size)?\b|批大小",
    "lr": r"\b(?:lr|learning[_ -]?rate)\b|学习率",
    "epoch": r"\bepochs?\b|训练轮数",
    "repeat": r"\b(?:repeats?|replicates?|trials?|runs?)\b|重复次数",
    "latency": r"\b(?:latency|delay)\b|时延|延迟",
    "accuracy": r"\baccuracy\b|准确率",
}
GAP_WORD = re.compile(r"待作者确认|未报告|未提供|\bnot reported\b|\bnot available\b|\bnot provided\b", re.I)
GRANULARITY = re.compile(r"\b(?:significant(?:ly)?|statistically)\b|显著")
EFFECT = re.compile(r"\b(?:improv(?:ed|es|ement)|outperform(?:ed|s)?|reduc(?:ed|es|tion)|lower|better|"
                    r"higher|versus|compared to)\b|优于|相比|提升|改善|降低|提高", re.I)
VERSION = re.compile(r"\bv?\d+(?:\.\d+){2,}(?:-[A-Za-z][\w.-]*)?\b")


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def below(root, name):
    raw = Path(name)
    resolved = (root / raw).resolve()
    if raw.is_absolute() or root not in resolved.parents:
        raise ValueError("source path must be a relative file inside the actual input directory")
    return resolved


def pointer(value, loc):
    if loc == "":
        return value
    if not isinstance(loc, str) or not loc.startswith("/"):
        raise ValueError("invalid RFC 6901 pointer")
    for part in loc[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", key):
            value = value[int(key)]
        elif isinstance(value, dict):
            value = value[key]
        else:
            raise ValueError("invalid RFC 6901 pointer target")
    return value


def cleaned(line):
    value = LOCATOR.sub(" ", line)
    value = REF.sub(" ", value)
    return LIST.sub(r"\1", value)


def quantities(text):
    """Keep literal formatting and unit; no percent or decimal conversion."""
    masked = VERSION.sub(" ", text)
    return [(m.group("number"), (m.group("unit") or "").lower())
            for m in NUMBER.finditer(masked)]


def nearby_categories(text, start, stop):
    # Treat the closest left/right field name within the same clause as a signal.
    left = re.split(r"[,，;；。|]", text[:start])[-1][-42:]
    right = re.split(r"[,，;；。|]", text[stop:])[0][:16]
    closest, distance = set(), float("inf")
    for label, pattern in ALIASES.items():
        hits = [len(left)-m.end() for m in re.finditer(pattern, left, re.I)]
        # Reverse patterns appear in prose such as "30 runs", not to the
        # right of a completed assignment ("seed 11 and batch size").
        hits += [m.start() for m in re.finditer(pattern, right, re.I) if not right[:m.start()].strip()]
        if hits and min(hits) <= distance:
            d = min(hits)
            if d < distance:
                closest.clear()
            distance = d
            closest.add(label)
    return closest


def explicit_words(text):
    return {k for k, value in PHASE_WORD.items() if re.search(value, text, re.I)}


def assigned_subjects(text):
    result = set()
    for label, pattern in ALIASES.items():
        if re.search(pattern, text, re.I):
            result.add(label)
    return result


def source_row(root, spec, cache):
    name = spec["source"]
    path = below(root, name)
    if path not in cache:
        blob = path.read_bytes()
        cache[path] = blob.decode("utf-8-sig"), sha(blob)
    text, source_hash = cache[path]
    quote = spec.get("quote")
    if not isinstance(quote, str) or not quote.strip() or len(quote) > 1500:
        raise ValueError("quote must be a nonempty verbatim excerpt of <= 1500 characters")
    declared = spec.get("sha256")
    if declared is not None and declared != source_hash:
        raise ValueError("source SHA-256 changed")
    if "pointer" in spec:
        locus = pointer(json.loads(text), spec["pointer"])
        if not isinstance(locus, str):
            locus = json.dumps(locus, ensure_ascii=False, separators=(",", ":"))
    else:
        first, last = spec["line"], spec.get("end_line", spec["line"])
        lines = text.splitlines()
        if type(first) is not int or type(last) is not int or not (1 <= first <= last <= len(lines)):
            raise ValueError("invalid 1-based original line range")
        locus = "\n".join(lines[first-1:last])
    if locus.count(quote) != 1:
        raise ValueError("quote must occur exactly once at the declared original locator")
    role = spec.get("role")
    if role not in ROLES:
        raise ValueError("unknown evidence role")
    if Path(name).name.lower() in {"case.json", "result.json", "task.md", "facts.json"}:
        raise ValueError("task / report must not be used as scientific evidence")
    return {**spec, "sha256": source_hash, "offset_in_locator": locus.index(quote)}


RUN_MARK = re.compile(r"\b(?:run(?:[_ -]?id)?)\s*[:=]\s*([A-Za-z0-9][A-Za-z0-9_.-]*)|\u8fd0\u884c(?:ID|\u7f16\u53f7)\s*[:=：]\s*([A-Za-z0-9][A-Za-z0-9_.-]*)", re.I)
COMMAND = re.compile(r"(?i)\b(?:python(?:3)?|Rscript|julia|matlab|torchrun|bash|snakemake|nextflow)\s+[^.\n]+")


def run_ids(quote):
    return {a or b for a, b in RUN_MARK.findall(quote)}


def reproducibility(trace, gaps):
    """Material to replay each reported run; commands are text and are never executed."""
    groups = {}
    for claim in trace:
        if not claim["verified"]:
            continue
        key = (claim.get("run_id") or "unlabeled", claim["phase"])
        row = groups.setdefault(key, {"run_id": key[0], "phase": key[1], "steps_and_settings": [],
                                       "command_evidence": [], "comparisons": []})
        validity = claim["source_replay"]
        row["steps_and_settings"].append({"line": claim["line"], "field": claim["field"], "text": claim["text"],
                                          "sources": validity})
        if claim["field"] == "reproducibility":
            row["command_evidence"].extend(v for v in validity if COMMAND.search(v["quote"]))
        if claim["field"] == "comparison":
            row["comparisons"].append({"line": claim["line"], "comparator": claim.get("comparator"),
                                       "fairness": claim.get("fairness", "review rationale"),
                                       "statistics": claim.get("statistics", "see original evidence")})
    return {"runs": list(groups.values()), "gaps": gaps,
            "execution": "documented_only", "note": "Exact source quotes supplied; commands were not executed."}


def audit(root, draft, plan, evidence_files=None):
    root = root.resolve()
    lines = draft.read_text(encoding="utf-8-sig").splitlines()
    reports, trace, cache = [], [], {}
    seen = set()

    def finding(code, line, message, severity="error"):
        reports.append({"code": code, "severity": severity, "line": line,
                        "message": message, "hint": "核对原件、适用条件与原文位置"})

    claims = plan.get("claims", [])
    if not isinstance(claims, list):
        finding("PLAN_INVALID", 0, "claims 必须为对象数组。")
        claims = []
    for row in claims:
        if not isinstance(row, dict):
            finding("PLAN_INVALID", 0, "claims 内的每个条目必须是对象。")
            continue
        i = row.get("line")
        if type(i) is not int or not 1 <= i <= len(lines) or i in seen:
            finding("MANUSCRIPT_LOCATOR", 0, "主张行重复、越界或不是实际行号。")
            continue
        seen.add(i)
        before = len(reports)
        text = lines[i-1]
        if not text.strip() or row.get("text") != text:
            finding("MANUSCRIPT_CHANGED", i, "草稿行已改变；重新复核并同步证据。")
            continue
        if (row.get("field") not in FIELDS or row.get("phase") not in PHASES
                or not isinstance(row.get("rationale"), str) or not row["rationale"].strip()
                or row.get("review") != "aligned"):
            finding("SEMANTIC_REVIEW_MISSING", i, "需记录科学语义复核、实验阶段、字段与依据。")
        verified = []
        candidates = row.get("evidence", [])
        if not isinstance(candidates, list):
            finding("PLAN_INVALID", i, "evidence 必须为对象数组。")
            candidates = []
        for evidence in candidates:
            try:
                if evidence_files is not None and below(root, evidence["source"]) not in evidence_files:
                    raise ValueError("source was not selected as evidence by the case")
                verified.append(source_row(root, evidence, cache))
            except (OSError, UnicodeError, ValueError, KeyError, IndexError, TypeError) as e:
                finding("EXACT_SOURCE_MISSING", i, str(e))
        polished = cleaned(text)
        supported = [x for x in verified if x["role"] == "support"]
        if not supported and not (row.get("field") == "limitations" and any(x["role"] == "boundary" for x in verified)):
            finding("SUPPORT_MISSING", i, "没有能支持本行主要论断的原文短摘。")
        explicit_runs = set().union(*(run_ids(v["quote"]) for v in verified if v["role"] in {"support", "condition"}))
        declared_run = row.get("run_id")
        if declared_run is not None and (not isinstance(declared_run, str) or not declared_run.strip()):
            finding("RUN_SCOPE", i, "run_id 必须为实际运行标识。")
        elif len(explicit_runs) > 1 or declared_run and explicit_runs and declared_run not in explicit_runs:
            finding("RUN_SCOPE", i, "主张混入其他运行的原文，或声明的运行与日志不一致。")
        if declared_run is None and len(explicit_runs) == 1:
            row = {**row, "run_id": next(iter(explicit_runs))}
        phase = row.get("phase")
        if phase not in {"general", None}:
            declared_by_body = explicit_words(polished)
            anchored = [v for v in verified if v["role"] in {"support", "condition"}]
            phases = set().union(*(explicit_words(v["quote"] + " " + v.get("pointer", "")) for v in anchored))
            if (declared_by_body and phase not in declared_by_body or phases and phase not in phases
                    or declared_by_body and phases and declared_by_body.isdisjoint(phases)):
                finding("EXPERIMENT_PHASE_MISMATCH", i, "正文、证据和计划的训练/验证/测试等阶段不一致。")
        if any(x["role"] == "contradiction" for x in verified):
            finding("SOURCE_CONFLICT", i, "尚有原始材料的反证；不能按已确认结果断言。")
        threshold = len(reports)
        # Require each displayed number with its unit in a relevant excerpt, not the global facts pool.
        for m in NUMBER.finditer(VERSION.sub(lambda m: " " * len(m[0]), polished)):
            item = (m.group("number"), (m.group("unit") or "").lower())
            if item[0].endswith("-") or re.match(r"\d{4}-\d\d", polished[m.start():]):
                continue
            numeric_evidence = [v for v in verified if v["role"] != "contradiction" and item in quantities(v["quote"])]
            if not numeric_evidence:
                finding("SCOPED_VALUE_MISSING", i, f"{item[0]}{item[1]} 未出现在该行绑定的具体证据中。")
                continue
            field = nearby_categories(polished, m.start("number"), m.end("number"))
            evidence_field = [v for v in numeric_evidence
                              if field & assigned_subjects(v["quote"] + " " + v.get("pointer",""))]
            if field and not evidence_field:
                finding("PARAMETER_ROLE_MISMATCH", i, f"{item[0]}{item[1]} 有来源，但尚未绑定至对应参数/指标。")
            elif field and not any(not assigned_subjects(v["quote"]) or len(assigned_subjects(v["quote"])) == 1
                                    or any(item == (k.group("number"), (k.group("unit") or "").lower()) and
                                           field & nearby_categories(v["quote"], k.start("number"), k.end("number"))
                                           for k in NUMBER.finditer(v["quote"])) for v in evidence_field):
                finding("PARAMETER_ROLE_MISMATCH", i, f"原文中 {item[0]}{item[1]} 属于另一个参数/指标。")
        for version in VERSION.findall(polished):
            if not any(re.search(r"(?<![\w.])" + re.escape(version) + r"(?![\w.])", x["quote"]) for x in verified):
                finding("SCOPED_VERSION_MISSING", i, f"版本 {version} 缺少同一实验的对应来源。")
        if row.get("field") == "comparison" and EFFECT.search(polished):
            comparator = [x for x in verified if x["role"] == "comparison"]
            if not comparator or not row.get("comparator"):
                finding("COMPARISON_EVIDENCE_MISSING", i, "比较句必须有具名对照、对照数据及条件检查。")
            if phase not in {"general", None} and any(
                (phases := explicit_words(x["quote"] + " " + x.get("pointer", ""))) and phase not in phases
                for x in comparator
            ):
                finding("COMPARATOR_PHASE_MISMATCH", i, "对照来自不同数据阶段，不能直接比较结果。")
            if row.get("fairness") in {"different_budget", "different_metric", "different_split"}:
                finding("COMPARISON_NOT_MATCHED", i, "已明确不匹配的对照条件下不得直接断言改进。")
            if GRANULARITY.search(polished) and not any(GRANULARITY.search(x["quote"]) for x in verified):
                finding("INFERENCE_UNSUPPORTED", i, "描述性差异不能自动称为统计显著。")
        trace.append({**row, "source_replay": verified, "numeric_check": len(reports) == threshold, "verified": len(reports) == before})

    inside_fence = False
    for i, line in enumerate(lines, 1):
        sep = line.lstrip()
        if sep.startswith(("```", "~~~")):
            inside_fence = not inside_fence
            continue
        if not sep or sep.startswith(("#","<!--")) or TABLE_SEP.fullmatch(line):
            continue
        core = cleaned(line)
        if re.search(r"\[\[TODO:|\{\{[^{}]+\}\}", core, re.I):
            finding("UNFINISHED_SCAFFOLD", i, "仍存在骨架/占位符，不能作为已完成章节。")
        if i not in seen and (quantities(core) or VERSION.search(core) or inside_fence and re.search(r"\S", core)
                              or EFFECT.search(core) and not GAP_WORD.search(core)):
            finding("UNMAPPED_NUMERIC_OR_CLAIM", i, "含数值、版本、命令或比较措辞的行没有有效证据计划。")
    coverage = plan.get("coverage", {})
    if not isinstance(coverage, dict):
        finding("PLAN_INVALID", 0, "coverage 必须为对象。")
        coverage = {}
    missing = {}
    for field in FIELDS:
        disposition = coverage.get(field, {})
        if not isinstance(disposition, dict):
            disposition = {}
        status = disposition.get("state")
        if status == "covered":
            if not any(r.get("field") == field and r["verified"] and r["source_replay"] for r in trace):
                finding("COVERAGE_NOT_BACKED", 0, f"{field} 声称覆盖，但找不到对应的正文回链。")
        elif status in {"missing", "not_required", "conflict"} and isinstance(disposition.get("reason"), str) and disposition["reason"].strip():
            if status != "not_required":
                missing[field] = disposition
        else:
            finding("COVERAGE_UNDECLARED", 0, f"未说明 {field} 的覆盖或缺项。")
    if not any(r["verified"] and r["source_replay"] and any(
            item["role"] in {"support", "boundary"} for item in r["source_replay"]) for r in trace):
        finding("NO_REVIEWED_CHAPTER", 0, "没有可重放证据支持的正文。")
    return {"findings": reports, "draft_sha256": sha(draft.read_bytes()), "claims": trace,
            "gap_dispositions": missing, "coverage": coverage,
            "reproduction": reproducibility(trace, missing),
            "source_sha256": {str(p.relative_to(root).as_posix()): i[1] for p, i in cache.items()},
            "scope": "Mechanical checks replay text and literal bindings; entailment and scientific sufficiency require Agent review.",
            "ok": not [x for x in reports if x["severity"] == "error"]}
