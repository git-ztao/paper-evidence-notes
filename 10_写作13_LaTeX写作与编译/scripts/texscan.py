"""LaTeX source scanner: turn a .tex file into positioned state.

Why a scanner and not a pile of regexes. Almost every LaTeX failure worth
reporting is a question about *state*:

    is this `&` inside a tabular, or a typo?
    is this `_` inside math, or a missing `$`?
    is this `\\end{...}` real, or pasted text inside a listing?

A regex cannot tell those apart, and a checker built on regexes therefore
either drowns the author in false alarms or -- worse -- stays quiet. This
module produces the state as data, so every later check can ask a positional
question and get a positional answer: file, line, column, and the exact
snippet that will be blamed by the compiler.

What comes out (all offsets are character offsets into the decoded text):

    braces    [{"kind": "open"|"close", "offset", "line", "col"}]
    envs      [{"kind": "begin"|"end", "name", "offset", "line", "col"}]
    math      [{"kind": "$"|"$$"|"\\("|"\\[", "start", "end", "line"}]
    commands  [{"name", "offset", "line", "col"}]
    specials  [{"char": "&"|"_"|"^", "offset", "line", "math": bool}]
    verbatim  [{"env", "start", "end", "closed", "line"}]
    comments  [{"start", "end", "line"}]
    scan_errors  state-machine level problems (unclosed math, nested math...)

The scanner is deliberately permissive: it does not judge, it only records.
Judgement lives in check.py, where each rule can cite the state it relied on.
"""

import bisect
import io
import os

# Environments whose body is taken literally: no comments, no math, no braces.
VERBATIM_ENVS = frozenset([
    "verbatim", "verbatim*", "Verbatim", "Verbatim*", "BVerbatim",
    "lstlisting", "minted", "alltt", "comment", "filecontents",
    "filecontents*",
])

# Environments that are, by themselves, math mode.
MATH_ENVS = frozenset([
    "equation", "equation*", "align", "align*", "alignat", "alignat*",
    "gather", "gather*", "multline", "multline*", "flalign", "flalign*",
    "displaymath", "math", "eqnarray", "eqnarray*",
])

# Environments in which `&` is an alignment tab rather than an error.
ALIGN_ENVS = frozenset([
    "tabular", "tabular*", "tabularx", "tabulary", "longtable", "array",
    "align", "align*", "aligned", "alignat", "alignat*", "flalign",
    "flalign*", "matrix", "pmatrix", "bmatrix", "vmatrix", "Vmatrix",
    "cases", "split", "eqnarray", "eqnarray*", "gather", "gather*",
    "multline", "multline*", "subequations",
])

# Environments that carry a column specification as their first argument.
COLSPEC_ENVS = frozenset(["tabular", "tabular*", "tabularx", "tabulary",
                          "array", "longtable"])

# Commands whose first argument is a *name*, a *path*, a *key* or a
# *comma-list* rather than running text. Inside those arguments `_`, `&`, `%`,
# `#` carry no special meaning to the reader, so scanning them as body text
# would produce exactly the kind of false alarm this skill exists to avoid:
#   \includegraphics{fig_yolo_v8.pdf}    -> would look like "missing $"
#   \url{http://x/a_b?c=1&d=2}           -> would look like "misplaced &"
#   \label{eq:pde_1d}                    -> would look like "missing $"
# The trade-off is explicit: a genuine error inside such an argument is not
# reported by the structural checks. It is still reported by the compiler when
# one is available, and by the reference resolver for \label/\ref/\cite.
ARG_ONLY = frozenset("""
documentclass usepackage RequirePackage PassOptionsToPackage
label ref pageref eqref autoref nameref cref Cref crefrange Crefrange
cite citep citet citealt citealp citeauthor citeyear nocite
parencite textcite autocite footcite fullcite
bibliography bibliographystyle addbibresource printbibliography
input include includeonly inputencoding url nolinkurl href hyperlink
includegraphics includepdf lstinputlisting inputminted inputminted
graphicspath DeclareGraphicsExtensions
multicolumn multirow newcolumntype
captionsetup hypersetup geometry newgeometry restoregeometry
setlength addtolength settowidth settoheight settodepth
lstset setminted sisetup microtypesetup titlespacing titleformat
fancyhead fancyfoot fancyhf lhead chead rhead lfoot cfoot rfoot
definecolor color textcolor colorbox
newenvironment renewenvironment newtheorem
setcounter addtocounter newcounter
text intertext mbox hbox operatorname texorpdfstring
""".split())

# Float environments whose \caption steps the matching counter.
FLOAT_ENVS = {"figure": "figure", "figure*": "figure",
              "table": "table", "table*": "table"}


def _is_letter(ch):
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z")


def read_text(path):
    """Read UTF-8 with a fallback chain, because .tex files travel badly.

    A file saved as UTF-8 with BOM is common on Windows; a file saved as
    latin-1 usually still compiles, so refusing to read it would be wrong.
    """
    with io.open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "replace"), "latin-1"


class Source(object):
    """A decoded file plus an offset -> (line, col) map."""

    __slots__ = ("path", "name", "text", "encoding", "line_starts")

    def __init__(self, path, text=None):
        self.path = os.path.abspath(path)
        self.name = os.path.basename(self.path)
        if text is None:
            text, enc = read_text(self.path)
        else:
            enc = "utf-8"
        self.text = text
        self.encoding = enc
        self.line_starts = [0]
        for idx, ch in enumerate(text):
            if ch == "\n":
                self.line_starts.append(idx + 1)

    def pos(self, offset):
        offset = max(0, min(offset, len(self.text)))
        line = bisect.bisect_right(self.line_starts, offset)
        return line, offset - self.line_starts[line - 1] + 1

    def line_text(self, line):
        if line < 1 or line > len(self.line_starts):
            return ""
        start = self.line_starts[line - 1]
        end = (self.line_starts[line] - 1
               if line < len(self.line_starts) else len(self.text))
        return self.text[start:end]

    def snippet(self, offset, width=60):
        line, col = self.pos(offset)
        raw = self.line_text(line).strip()
        if len(raw) > width:
            raw = raw[:width - 3] + "..."
        return {"line": line, "col": col, "text": raw}


class _Scanner(object):
    def __init__(self, src):
        self.src = src
        self.text = src.text
        self.n = len(self.text)
        self.i = 0
        self.braces = []
        self.envs = []
        self.env_stack = []
        self.math = []
        self.math_open = None
        self.commands = []
        self.specials = []
        self.verbatim = []
        self.comments = []
        self.scan_errors = []

    # ---------------------------------------------------------------- helpers
    def peek(self, k=0):
        j = self.i + k
        return self.text[j] if 0 <= j < self.n else ""

    def in_math(self):
        if self.math_open is not None:
            return True
        for env in self.env_stack:
            if env["name"] in MATH_ENVS:
                return True
        return False

    def in_align_env(self):
        for env in self.env_stack:
            if env["name"] in ALIGN_ENVS:
                return True
        return False

    def _skip_space_and_comments(self):
        while self.i < self.n:
            ch = self.text[self.i]
            if ch in " \t\r\n":
                self.i += 1
            elif ch == "%":
                nl = self.text.find("\n", self.i)
                self.i = self.n if nl < 0 else nl
            else:
                return

    def _skip_optional(self):
        """Skip a balanced [...] optional argument (already at '[')."""
        depth = 0
        while self.i < self.n:
            ch = self.text[self.i]
            if ch == "\\":
                self.i += 2
                continue
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    self.i += 1
                    return
            self.i += 1

    def _group_after(self):
        """Read the next {...} group as text, skipping whitespace first."""
        self._skip_space_and_comments()
        if self.peek() != "{":
            return None
        return self._read_group()

    def _read_group(self):
        # Record the opening brace up front: if the group turns out to be
        # unterminated, the checker must still see an unbalanced brace at the
        # place the author has to fix, not a silent end-of-file.
        open_at = self.i
        self.braces.append({"kind": "open", "offset": open_at})
        depth = 0
        j = self.i
        while j < self.n:
            ch = self.text[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    content = self.text[self.i + 1:j]
                    self.braces.append({"kind": "close", "offset": j})
                    self.i = j + 1
                    return content.strip()
            j += 1
        self.i = self.n
        return None

    def _colspec_after(self):
        save = self.i
        self._skip_space_and_comments()
        if self.peek() == "[":
            self._skip_optional()
            self._skip_space_and_comments()
        if self.peek() == "{":
            return self._read_group()
        self.i = save
        return None

    # ----------------------------------------------------------------- pieces
    def _comment(self):
        nl = self.text.find("\n", self.i)
        end = self.n if nl < 0 else nl
        self.comments.append({"start": self.i, "end": end})
        self.i = end

    def _open_math(self, kind, offset):
        if self.math_open is not None:
            self.scan_errors.append({
                "code": "NESTED_MATH", "offset": offset,
                "outer_offset": self.math_open["start"],
                "inner_kind": kind, "outer_kind": self.math_open["kind"],
            })
            return False
        self.math_open = {"kind": kind, "start": offset, "end": None}
        return True

    def _close_math(self, closer, offset):
        if self.math_open is None:
            self.scan_errors.append({"code": "STRAY_MATH_CLOSE",
                                     "offset": offset, "closer": closer})
            return
        self.math_open["end"] = offset + len(closer)
        self.math.append(self.math_open)
        self.math_open = None

    def _backslash(self):
        start = self.i
        nxt = self.i + 1
        if nxt < self.n and _is_letter(self.text[nxt]):
            k = nxt
            while k < self.n and _is_letter(self.text[k]):
                k += 1
            name = self.text[nxt:k]
            self.i = k
            self._on_command(start, name)
            return
        sym = self.text[nxt] if nxt < self.n else ""
        self.i = nxt + 1
        if sym == "(":
            self._open_math("\\(", start)
        elif sym == "[":
            self._open_math("\\[", start)
        elif sym == ")":
            self._close_math("\\)", start)
        elif sym == "]":
            self._close_math("\\]", start)
        elif sym == "\\":
            # \\ or \\*  -- a line break, also steps \hline alignment
            if self.peek() == "*":
                self.i += 1
            self.commands.append({"name": "\\\\", "offset": start})

    def _on_command(self, start, name):
        record = {"name": name, "offset": start, "math": self.in_math()}
        self.commands.append(record)
        if name == "begin":
            label = self._group_after()
            if label is not None:
                record["arg"] = label
                self._begin_env(label, start)
        elif name == "end":
            label = self._group_after()
            if label is not None:
                record["arg"] = label
                self._end_env(label, start)
        elif name == "verb":
            self._verb()
        elif name in ARG_ONLY:
            save = self.i
            if self.peek() == "*":
                self.i += 1
            if self.peek() == "[":
                self._skip_optional()
            self._skip_space_and_comments()
            if self.peek() == "[":
                self._skip_optional()
                self._skip_space_and_comments()
            arg = self._group_after()
            if arg is not None:
                record["arg"] = arg
                if name in ("crefrange", "Crefrange", "setcounter", "addtocounter"):
                    second = self._group_after()
                    if second is not None:
                        record["arg2"] = second
            else:
                self.i = save

    def _begin_env(self, label, start):
        entry = {"kind": "begin", "name": label, "offset": start}
        if label in COLSPEC_ENVS:
            if label in ("tabular*", "tabularx", "tabulary"):
                # These environments take a target width before the column spec.
                self._skip_space_and_comments()
                if self.peek() == "{":
                    self._read_group()
            spec = self._colspec_after()
            if spec is not None:
                entry["colspec"] = spec
        self.envs.append(entry)
        self.env_stack.append({"name": label, "offset": start})
        if label in VERBATIM_ENVS:
            self._skip_verbatim(label, start)

    def _end_env(self, label, start):
        self.envs.append({"kind": "end", "name": label, "offset": start})
        if self.env_stack and self.env_stack[-1]["name"] == label:
            self.env_stack.pop()
        elif any(e["name"] == label for e in self.env_stack):
            while self.env_stack and self.env_stack[-1]["name"] != label:
                self.env_stack.pop()
            if self.env_stack:
                self.env_stack.pop()

    def _skip_verbatim(self, label, start):
        marker = "\\end{%s}" % label
        found = self.text.find(marker, self.i)
        if found < 0:
            self.verbatim.append({"env": label, "start": start,
                                  "end": self.n, "closed": False})
            self.scan_errors.append({"code": "UNCLOSED_VERBATIM",
                                     "offset": start, "env": label})
            self.i = self.n
            return
        self.verbatim.append({"env": label, "start": start, "end": found,
                              "closed": True})
        self.envs.append({"kind": "end", "name": label, "offset": found})
        if self.env_stack and self.env_stack[-1]["name"] == label:
            self.env_stack.pop()
        self.i = found + len(marker)

    def _verb(self):
        if self.peek() == "*":
            self.i += 1
        if self.i >= self.n:
            return
        delim = self.text[self.i]
        if _is_letter(delim):
            # \verb must be followed by a non-letter delimiter; TeX errors out
            self.scan_errors.append({"code": "VERB_BAD_DELIM",
                                     "offset": self.i - 1})
            return
        body_start = self.i + 1
        found = self.text.find(delim, body_start)
        nl = self.text.find("\n", body_start)
        if found < 0 or (0 <= nl < found):
            self.scan_errors.append({"code": "UNCLOSED_VERB",
                                     "offset": self.i - 1})
            self.i = self.n if nl < 0 else nl
            return
        self.verbatim.append({"env": "verb", "start": body_start,
                              "end": found, "closed": True})
        self.i = found + 1

    def _dollar(self):
        if self.math_open is None:
            if self.peek(1) == "$":
                self._open_math("$$", self.i)
                self.i += 2
            else:
                self._open_math("$", self.i)
                self.i += 1
            return
        if self.math_open["kind"] == "$$":
            if self.peek(1) == "$":
                self.math_open["end"] = self.i + 2
                self.math.append(self.math_open)
                self.math_open = None
                self.i += 2
            else:
                self.i += 1
            return
        self.math_open["end"] = self.i + 1
        self.math.append(self.math_open)
        self.math_open = None
        self.i += 1

    # ------------------------------------------------------------------- main
    def run(self):
        while self.i < self.n:
            ch = self.text[self.i]
            if ch == "%":
                self._comment()
            elif ch == "\\":
                self._backslash()
            elif ch == "$":
                self._dollar()
            elif ch == "{":
                self.braces.append({"kind": "open", "offset": self.i})
                self.i += 1
            elif ch == "}":
                self.braces.append({"kind": "close", "offset": self.i})
                self.i += 1
            elif ch in "&_^":
                self.specials.append({"char": ch, "offset": self.i,
                                      "math": self.in_math(),
                                      "align": self.in_align_env()})
                self.i += 1
            else:
                self.i += 1
        self._finish()
        return self

    def _finish(self):
        if self.math_open is not None:
            self.scan_errors.append({
                "code": "UNCLOSED_MATH", "offset": self.math_open["start"],
                "kind": self.math_open["kind"],
            })
            self.math_open["end"] = self.n
            self.math.append(self.math_open)
            self.math_open = None
        for env in self.env_stack:
            self.scan_errors.append({"code": "UNCLOSED_ENV",
                                     "offset": env["offset"],
                                     "env": env["name"]})
        self.env_stack = []


def _annotate(src, items, key="offset"):
    for item in items:
        off = item.get(key)
        if off is not None:
            line, col = src.pos(off)
            item["line"] = line
            item["col"] = col
    return items


def scan_source(src):
    """Scan one Source and return a dict of positioned structures."""
    sc = _Scanner(src).run()
    _annotate(src, sc.braces)
    _annotate(src, sc.envs)
    _annotate(src, sc.commands)
    _annotate(src, sc.specials)
    _annotate(src, sc.comments)
    _annotate(src, sc.scan_errors)
    _annotate(src, sc.verbatim)
    for span in sc.math:
        span["line"], span["col"] = src.pos(span["start"])
        span["end_line"], _ = src.pos(max(span["end"] - 1, span["start"]))
    return {
        "source": src,
        "braces": sc.braces,
        "envs": sc.envs,
        "math": sc.math,
        "commands": sc.commands,
        "specials": sc.specials,
        "verbatim": sc.verbatim,
        "comments": sc.comments,
        "scan_errors": sc.scan_errors,
    }


def scan_file(path):
    src = Source(path)
    return scan_source(src)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        sys.stdout.write("usage: texscan.py FILE.tex\n")
        raise SystemExit(2)
    res = scan_file(sys.argv[1])
    for key in ("braces", "envs", "math", "commands", "specials",
                "verbatim", "comments", "scan_errors"):
        sys.stdout.write("%-12s %d\n" % (key, len(res[key])))
    for err in res["scan_errors"]:
        sys.stdout.write("  %s line %s: %s\n"
                         % (err["code"], err.get("line"), err.get("env", "")))
