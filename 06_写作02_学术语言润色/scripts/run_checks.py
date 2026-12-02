#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Steps 4-6 in one pass: verify invariants, assemble output, self-audit.

    python3 scripts/run_checks.py --work /app/work --output /app/output
    python3 scripts/run_checks.py --work /app/work --output /app/output --note "按 C4 修复 2 处"

Why a wrapper exists
--------------------
The three steps must run in order, and step 5 happily assembles a result.json
from a manuscript that step 4 failed.  Running them separately means someone
can skip step 4 and still produce a plausible-looking deliverable, which is the
one mistake this skill is supposed to make impossible.  This wrapper runs all
three and returns a single exit code.

Exit 0 only when invariants pass AND audit reports no FAIL.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit as au          # noqa: E402
import build_result as br   # noqa: E402
import invariants as inv    # noqa: E402
import lib_common as lc     # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--status", default="ok",
                    choices=["ok", "partial", "unable_to_determine", "failed"])
    ap.add_argument("--note", action="append", default=[])
    ap.add_argument("--changes", default=None, help="defaults to the one next to polished.md")
    args = ap.parse_args(argv)

    # Resolve exactly like build_result.py does, otherwise a polished.md that
    # only exists in output/ makes step 1 report "error" on a good run.
    ch = args.changes or lc.locate_output("changes.tsv", args.work, args.output) \
        or os.path.join(args.work, "changes.tsv")
    pol = lc.locate_output("polished.md", args.work, args.output) \
        or os.path.join(args.work, "polished.md")

    print("== 1/3 invariants")
    rc_inv = inv.main(["--work", args.work, "--changes", ch, "--polished", pol])
    print("\n== 2/3 build_result")
    argv_br = ["--work", args.work, "--output", args.output, "--status", args.status]
    for n in args.note:
        argv_br += ["--note", n]
    br.main(argv_br)
    print("\n== 3/3 audit")
    rc_aud = au.main(["--work", args.work, "--output", args.output])

    print("\n" + "-" * 60)
    if rc_inv == 0 and rc_aud == 0:
        print("DONE  invariants pass, audit clean")
        return 0
    print("STOP  invariants=%s audit=%s -- fix the reports above, then run again"
          % ({0: "pass", 1: "violations", 2: "error"}.get(rc_inv, rc_inv),
             "fail" if rc_aud else "clean"))
    return 1


if __name__ == "__main__":
    sys.exit(main())
