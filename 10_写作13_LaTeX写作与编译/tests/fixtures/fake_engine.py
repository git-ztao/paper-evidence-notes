"""A stand-in TeX engine, so the live compile path can be tested anywhere.

The compile path is the part of this skill that a machine without TeX cannot
exercise, and an untested path is indistinguishable from a broken one. This
script implements just enough of the engine contract to drive it:

  * accepts `-interaction=`, `-file-line-error`, `-no-shell-escape`,
    `-output-directory DIR` and a .tex argument, like the real thing;
  * writes a `.log` containing both error formats TeX emits (`file:line:` and
    `! message` plus `l.<n>`), a warning and an overfull box;
  * writes an `.aux` that changes on the first run and stabilises on the
    second, which is exactly the signal the round driver uses to decide it has
    converged.

It is not a TeX implementation and must not be described as one. Its log is
fixed on purpose: the test asserts that *every* error in it is reported, which
is the behaviour that matters and the one `-halt-on-error` destroys.
"""

import os
import sys

LOG = r"""This is fakeTeX, Version 3.14159265 (pretend)
(fake format)
**paper.tex
(./paper.tex
./paper.tex:12: Undefined control sequence.
l.12 \foo
         {bar}
./paper.tex:20: Missing $ inserted.
l.20 a_b
! Misplaced alignment tab character &.
l.25 x & y
LaTeX Warning: Reference `fig:x' on input line 30 undefined.
Package hyperref Warning: Token not allowed in a PDF string on input line 33.
Overfull \hbox (12.3pt too wide) in paragraph at lines 40--42
 []
)
No pages of output.
"""


def main(argv):
    out_dir = "."
    tex = None
    for index, arg in enumerate(argv):
        if arg == "-output-directory" and index + 1 < len(argv):
            out_dir = argv[index + 1]
        elif arg.endswith(".tex"):
            tex = arg
    if tex is None:
        sys.stderr.write("fake engine: no .tex argument\n")
        return 2
    base = os.path.splitext(os.path.basename(tex))[0]
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    state = os.path.join(out_dir, ".fake-runs")
    runs = 1
    if os.path.exists(state):
        try:
            with open(state) as fh:
                runs = int(fh.read().strip() or "0") + 1
        except (OSError, ValueError):
            runs = 1
    with open(state, "w") as fh:
        fh.write(str(runs))

    # Run 1 writes labels; from run 2 the .aux is stable -- the condition the
    # driver must recognise as converged.
    if runs >= 2:
        aux = "\\relax\n\\newlabel{fig:x}{{1}{1}}\n"
    else:
        aux = "\\relax\n"
    with open(os.path.join(out_dir, base + ".aux"), "w") as fh:
        fh.write(aux)
    with open(os.path.join(out_dir, base + ".log"), "w") as fh:
        fh.write(LOG)
    sys.stdout.write("fake engine: run %d\n" % runs)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
