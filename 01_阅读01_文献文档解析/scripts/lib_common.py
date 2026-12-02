#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared helpers for the pdf-parse-with-anchors skill.

Standard library only, on purpose: the evaluation image is not assumed to ship
poppler, mutool, pdfminer or a TeX distribution.  Everything here is
deterministic so two runs on the same file produce byte-identical JSON.
"""

import json
import os
import re
import unicodedata

# ------------------------------------------------------------------ io

def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:                                   # noqa: BLE001
        return default


def write_json(path, obj):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def write_text(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_table(path):
    """CSV/TSV sniffing reader.  Returns list[dict]."""
    import csv
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        delim = "\t" if sample.count("\t") >= sample.count(",") else ","
        return [{(k or "").strip(): (v or "").strip() for k, v in r.items()}
                for r in csv.DictReader(fh, delimiter=delim)]


def read_document(path):
    """Read a document into plain text. Returns (text, format).

    PDF is handled by pdfread.py; here we cover the other inputs a case folder
    may hold. DOCX is unzipped and its run text joined per paragraph, so table
    cell markup is not mistaken for body text.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        return _read_docx(path), "docx"
    if ext in (".txt", ".md", ".markdown", ".csv", ".tsv", ".tex"):
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            return fh.read(), ext.lstrip(".")
    if ext == ".doc":
        raise ValueError("旧版 .doc 需先另存为 .docx 或 PDF，本工具不做二进制转换")
    raise ValueError("unsupported input: %s" % ext)


_DOCX_TOKEN = re.compile(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|<w:tab\s*/>|<w:br\s*/>",
                         re.S)
_DOCX_PARA = re.compile(r"</w:p>")


def _read_docx(path):
    import zipfile
    with zipfile.ZipFile(path) as zf:
        name = "word/document.xml"
        if name not in zf.namelist():
            raise ValueError("docx 内缺少 word/document.xml")
        xml = zf.read(name).decode("utf-8", "replace")
    parts = []
    for m in _DOCX_TOKEN.finditer(xml):
        if m.group(1) is not None:
            parts.append(m.group(1))
        else:
            parts.append("\t" if "tab" in m.group(0) else "\n")
    text = "".join(parts)
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = re.sub(r"<[^>]{1,40}>", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ------------------------------------------------------------------ text

CJK = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
LATIN = re.compile(r"[A-Za-z]")
SENT_END = ".!?。！？;；:："


def detect_lang(text):
    cjk = len(CJK.findall(text or ""))
    latin = len(LATIN.findall(text or ""))
    if not cjk and not latin:
        return "unknown"
    if cjk and latin:
        ratio = cjk / float(cjk + latin)
        if ratio > 0.75:
            return "zh"
        if ratio < 0.05:
            return "en"
        return "mixed"
    return "zh" if cjk else "en"


def norm_space(s):
    return re.sub(r"[ \t\u00a0]+", " ", (s or "")).strip()


def nfkc(s):
    return unicodedata.normalize("NFKC", s or "")


def strip_ligatures(s):
    """PDF text often carries ligature codepoints that break string matching."""
    table = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
             "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st",
             "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-",
             "\u2014": "-", "\u2018": "'", "\u2019": "'",
             "\u201c": '"', "\u201d": '"', "\u00ad": ""}
    out = []
    for ch in s or "":
        out.append(table.get(ch, ch))
    return "".join(out)


def join_lines(lines):
    """Join wrapped lines without inventing or dropping a space.

    A line that ends a word must not gain a space before punctuation; a CJK line
    must not gain a space at all.
    """
    out = ""
    for raw in lines:
        line = norm_space(raw)
        if not line:
            continue
        if not out:
            out = line
            continue
        if out.endswith("-") and not out.endswith("--"):
            out = out[:-1] + line                       # keep the word whole
        elif CJK.match(out[-1]) or CJK.match(line[0]):
            out += line
        elif out[-1] in "([{/":
            out += line
        else:
            out += " " + line
    return out


def split_sentences(text):
    """Sentence split that survives decimals, abbreviations and citations."""
    text = text or ""
    spans, start, i, n = [], 0, 0, len(text)
    abbrev = {"al", "e.g", "i.e", "fig", "figs", "eq", "eqs", "ref", "refs",
              "no", "vol", "pp", "cf", "sec", "tab", "dr", "vs", "etc"}
    while i < n:
        ch = text[i]
        if ch not in ".!?。！？":
            i += 1
            continue
        prev_digit = i > 0 and text[i - 1].isdigit()
        next_digit = i + 1 < n and text[i + 1].isdigit()
        if ch == "." and prev_digit and next_digit:
            i += 1
            continue
        j = i - 1
        while j >= 0 and (text[j].isalpha() or text[j] == "."):
            j -= 1
        word = text[j + 1:i].strip(".").lower()
        if word in abbrev or (len(word) == 1 and word.isalpha()):
            i += 1
            continue
        k = i + 1
        while k < n and text[k] in " \t\n":
            k += 1
        if k < n and (CJK.match(text[k]) or text[k].isupper() or text[k].isdigit()
                      or text[k] in "\"'“‘（(["):
            spans.append((start, i + 1))
            start = i + 1
        i += 1
    if start < n and text[start:].strip():
        spans.append((start, n))
    return [text[a:b].strip() for a, b in spans if text[a:b].strip()]
