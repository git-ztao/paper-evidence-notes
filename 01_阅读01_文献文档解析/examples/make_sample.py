"""生成最小示例用的演示 PDF（纯标准库，不含任何真实论文内容）。

产出的两页双栏 PDF 只用于演示 `scripts/extract.py` 的输入输出形状：
左右两栏各 4 行、每页有页眉、页脚与一个通栏标题，左栏首行带一个上标引注。

用法:
    python examples/make_sample.py                      # 写到 examples/demo.pdf
    python examples/make_sample.py --out /tmp/demo.pdf  # 指定路径
    python examples/make_sample.py --pages 4            # 生成 4 页

> 这是示例数据，不是赛事案例，也不是任何论文的解析结论。
"""

import argparse
import io
import os

HEAD = "Journal of Fixture Studies vol. 12 no. 3"


def _esc(text):
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def write_pdf(path, pages):
    """pages: list of list of (x, y, size, text)，坐标为 PDF 点，y 向上。"""
    objs = []
    objs.append("<< /Type /Catalog /Pages 2 0 R >>")
    n_pages = len(pages)
    kids = " ".join("%d 0 R" % (3 + i * 2) for i in range(n_pages))
    objs.append("<< /Type /Pages /Count %d /Kids [%s] >>" % (n_pages, kids))
    font_num = 3 + n_pages * 2
    for i, items in enumerate(pages):
        body = ["BT"]
        for x, y, size, text in items:
            body.append("/F1 %.2f Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj"
                        % (size, x, y, _esc(text)))
        body.append("ET")
        stream = "\n".join(body)
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                    "/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                    % (font_num, 4 + i * 2))
        objs.append("<< /Length %d >>\nstream\n%s\nendstream"
                    % (len(stream.encode("latin-1")), stream))
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                "/Encoding /WinAnsiEncoding >>")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(("%d 0 obj\n%s\nendobj\n" % (i, obj)).encode("latin-1"))
    xref = out.tell()
    out.write(("xref\n0 %d\n" % (len(objs) + 1)).encode("latin-1"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(("%010d 00000 n \n" % off).encode("latin-1"))
    out.write(("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
               % (len(objs) + 1, xref)).encode("latin-1"))
    with open(path, "wb") as fh:
        fh.write(out.getvalue())
    return path


def two_column_pages(n=2):
    pages = []
    for p in range(n):
        items = []
        # 页眉与页码：每页重复，必须不进正文
        items.append((60, 800, 8, HEAD))
        items.append((500, 800, 8, "2026"))
        items.append((290, 40, 9, "%d" % (p + 1)))
        # 通栏标题，跨过栏缝
        items.append((60, 760, 14, "Section %d: layout probe" % (p + 1)))
        y = 730
        for k in range(4):
            items.append((60, y, 10, "LEFT%d-%d alpha beta gamma delta." % (p + 1, k + 1)))
            if k == 0:
                # 上标引注：字号更小、基线上移，不能独立成段也不能丢
                items.append((232, y + 3, 6, "[7]"))
            y -= 14
        y = 730
        for k in range(4):
            items.append((320, y, 10, "RIGHT%d-%d epsilon zeta eta theta." % (p + 1, k + 1)))
            y -= 14
        pages.append(items)
    return pages


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="生成一个演示用的双栏 PDF")
    ap.add_argument("--out", default=os.path.join(here, "demo.pdf"))
    ap.add_argument("--pages", type=int, default=2)
    args = ap.parse_args()
    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    write_pdf(args.out, two_column_pages(max(1, args.pages)))
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
