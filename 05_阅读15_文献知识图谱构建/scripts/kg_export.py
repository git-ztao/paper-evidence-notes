"""Export the graph into formats other tools can open.

Three outputs, because the three audiences differ:

  graph.graphml    Gephi / yEd / networkx -- nodes keep evidence as attributes
  graph.html       a single self-contained page a reviewer can read without
                   installing anything (no CDN, no JavaScript framework)
  graph.md         a citable table for a report; every row carries page numbers

Ids are preserved from graph.json so a report can cite `n7` and a reviewer can
find `n7` in the export without a second mapping.
"""

import argparse
import io
import os
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import material as mt                                   # noqa: E402


def to_graphml(data):
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
           '  <key id="type" for="node" attr.name="type" attr.type="string"/>',
           '  <key id="evidence" for="node" attr.name="evidence" attr.type="string"/>',
           '  <key id="strength" for="edge" attr.name="strength" attr.type="string"/>',
           '  <key id="quote" for="edge" attr.name="quote" attr.type="string"/>',
           '  <graph id="G" edgedefault="directed">']
    for node in data["nodes"]:
        ev = node["evidence"][0] if node["evidence"] else {}
        label = "%s (%s)" % (node["name"], node["type"])
        out.append('    <node id="%s"><data key="type">%s</data>'
                   '<data key="evidence">%s</data></node>'
                   % (node["id"], escape(node["type"]),
                      escape(mt.evidence_location(ev))))
        out[-1] = out[-1].replace("<node id=\"%s\">" % node["id"],
                                  "<node id=\"%s\">" % escape(node["id"]), 1)
        out[-1] = out[-1].replace("</node>", "</node><!-- %s -->" % escape(label.replace("--", " — ")))
    for edge in data["edges"]:
        quote = edge["evidence"][0]["quote"][:160] if edge["evidence"] else ""
        out.append('    <edge id="%s" source="%s" target="%s">'
                   '<data key="strength">%s</data>'
                   '<data key="quote">%s</data></edge>'
                   % (edge["id"], edge["src"], edge["dst"],
                      escape(edge["strength"]), escape(quote)))
    out.append('  </graph>')
    out.append('</graphml>')
    return "\n".join(out) + "\n"


def to_markdown(data):
    lines = ["# 知识图谱导出", "",
             "节点 %d 个，关系 %d 条；每行末尾为证据位置。" % (len(data["nodes"]),
                                                     len(data["edges"])), "",
             "## 节点", "", "| id | 名称 | 类型 | 置信度 | 证据 |", "|-|-|-|-|-|"]
    for node in data["nodes"]:
        ev = node["evidence"][0] if node["evidence"] else {}
        lines.append("| %s | %s | %s | %s | %s |"
                     % (node["id"], node["name"], node["type"],
                        node["confidence"], mt.evidence_location(ev)))
    lines += ["", "## 关系", "",
              "| id | 主体 | 关系 | 客体 | 强度 | 证据 |", "|-|-|-|-|-|-|"]
    for edge in data["edges"]:
        ev = edge["evidence"][0] if edge["evidence"] else {}
        lines.append("| %s | %s | %s | %s | %s | %s |"
                     % (edge["id"], edge["src_name"], edge["type"], edge["dst_name"],
                        edge["strength"], mt.evidence_location(ev)))
        if ev.get("quote"):
            lines.append("|  |  |  “%s” |  |  |  |" % ev["quote"][:150])
    if data.get("alias_merges"):
        lines += ["", "## 别名合并", "", "| 主名 | 别名 | 依据 |", "|-|-|-|"]
        for merge in data["alias_merges"]:
            lines.append("| %s | %s | %s |" % (merge["canonical"], merge["alias"],
                                               merge.get("reason", "")))
    if data.get("alias_candidates"):
        lines += ["", "## 待人工确认的别名（未合并）", "",
                  "| A | B | 原因 | 位置 |", "|-|-|-|-|"]
        for cand in data["alias_candidates"][:20]:
            location = " / ".join(mt.evidence_location(x) for x in cand.get("evidence", [])) \
                if isinstance(cand.get("evidence"), list) else mt.evidence_location(cand)
            lines.append("| %s | %s | %s | %s |"
                         % (cand["a"], cand["b"], cand["reason"],
                            location))
    return "\n".join(lines) + "\n"


def to_html(data):
    rows = []
    for edge in data["edges"]:
        ev = edge["evidence"][0] if edge["evidence"] else {}
        rows.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                    "<td class='q'>%s<small>%s</small></td></tr>"
                    % (escape(edge["src_name"]), escape(edge["type"]),
                       escape(edge["dst_name"]), escape(edge["strength"]),
                       escape((ev.get("quote") or "")[:180]),
                       escape(mt.evidence_location(ev))))
    nodes = "".join("<li><b>%s</b> <span class='t'>%s</span> "
                    "<small>%s</small></li>"
                    % (escape(n["name"]), escape(n["type"]),
                       escape(mt.evidence_location(n["evidence"][0] if n["evidence"] else {})))
                    for n in data["nodes"])
    return ("<!doctype html><html lang='zh'><meta charset='utf-8'>"
            "<title>知识图谱</title><style>"
            "body{font:15px/1.6 system-ui,-apple-system,'Segoe UI',sans-serif;"
            "margin:32px;color:#1a1a1a;background:#fff}"
            "h1{font-size:22px;margin:0 0 4px}table{border-collapse:collapse;"
            "width:100%%;margin-top:12px}th,td{border-bottom:1px solid #e6e6e6;"
            "padding:6px 8px;text-align:left;vertical-align:top}"
            "th{background:#fafafa;font-weight:600}.q{color:#333}"
            "small{display:block;color:#888;font-size:12px}"
            "ul{padding-left:18px;columns:2}.t{color:#666;font-size:12px}"
            "</style><h1>知识图谱</h1><p>节点 %d · 关系 %d · 每条关系附原文引用</p>"
            "<h2>节点</h2><ul>%s</ul><h2>关系</h2><table>"
            "<tr><th>主体</th><th>关系</th><th>客体</th><th>强度</th><th>证据</th></tr>"
            "%s</table></html>"
            % (len(data["nodes"]), len(data["edges"]), nodes, "".join(rows)))


def main(argv=None):
    ap = argparse.ArgumentParser(description="export the graph")
    ap.add_argument("--graph", default="graph.json")
    ap.add_argument("--out", default=".")
    args = ap.parse_args(argv)
    data = mt.read_json(args.graph, None)
    if not data:
        sys.stderr.write("graph not found: %s\n" % args.graph)
        return 2
    paths = []
    for name, render in (("graph.graphml", to_graphml),
                         ("graph.md", to_markdown),
                         ("graph.html", to_html)):
        path = os.path.join(args.out, name)
        mt.write_text(path, render(data))
        paths.append(path)
    for path in paths:
        sys.stdout.write("wrote %s\n" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
