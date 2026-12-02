"""Command vocabulary used to spot the one LaTeX error that has no message.

`! Undefined control sequence` is the most common TeX failure and the least
helpful: it names a line, not a cause. The cause is almost always one of

    * the package that defines the command was never loaded (\\toprule without
      booktabs, \\includegraphics without graphicx, \\cref without cleveref);
    * the command is misspelled (\\texbf, \\frac12, \\citep missing a letter);
    * the command is defined later than it is used, i.e. inside the document
      body rather than the preamble.

To distinguish "unknown because misspelled" from "unknown because this is
someone's custom macro in a .sty we were not given", the checks are graded:

    distance <= 1 to a known name, length >= 4  -> error, with candidates
    known package not loaded                    -> error, names the package
    otherwise                                   -> note only

That grading is why this table does not have to be complete to be useful. A
missing entry costs a note; a wrong entry would cost a false error, so the
table only contains names that ship with a standard TeX Live.
"""

# Core LaTeX2e kernel + the packages a paper almost always loads.
CORE = """
documentclass usepackage RequirePackage PassOptionsToPackage
begin end makeatletter makeatother ProvidesPackage ProvidesClass LoadClass
NeedsTeXFormat DeclareOption ProcessOptions ExecuteOptions
title author date thanks and maketitle
part chapter section subsection subsubsection paragraph subparagraph
appendix frontmatter mainmatter backmatter
tableofcontents listoffigures listoftables addcontentsline addtocontents
label ref pageref eqref autoref nameref cref Cref crefrange hyperref
cite citep citet citealt citeauthor citeyear nocite citealp
bibliography bibliographystyle printbibliography addbibresource
include input includeonly inputencoding
item itemsep parsep topsep
itemize enumerate description descriptionlabel
footnote footnotemark footnotetext footnotesize
emph textbf textit texttt textsc textrm textsf textsl textup textmd
textnormal underline uline uuline sout mbox hbox vbox fbox framebox
makebox parbox raisebox resizebox scalebox rotatebox reflectbox
rule hspace vspace hfill vfill dotfill hrulefill
smallskip medskip bigskip smallbreak bigbreak
newline linebreak nolinebreak pagebreak nopagebreak newpage clearpage
cleardoublepage clearadvantage noindent indent centering raggedright
raggedleft raggedbottom flushbottom sloppy fussy
newcounter setcounter addtocounter stepcounter refstepcounter value
arabic roman Roman alph Alph fnsymbol the
newcommand renewcommand providecommand newenvironment renewenvironment
NewDocumentCommand RenewDocumentCommand NewDocumentEnvironment
DeclareMathOperator DeclareRobustCommand DeclareTextCommand
def let edef xdef gdef expandafter noexpand csname endcsname
string number romannumeral protect relax bgroup egroup
phantom vphantom hphantom smash mathstrut strut
today TeX LaTeX LaTeXe XeTeX pdfTeX LuaTeX
hline cline hhline tabularnewline
multicolumn multirow arraystretch tabcolsep
caption subcaption subcaptionbox captionsetup captionof
figure table minipage wrapfigure wraptable
includegraphics graphicspath declaregraphics
lstinputlisting lstinline lstset
verb verbatim Verbatim
pagestyle thispagestyle pagenumbering fancyhead fancyfoot fancyhf
headrulewidth footrulewidth renewcommand
setlength addtolength settowidth settoheight settodepth
linespread baselinestretch
includepdf
todo missingfigure
color textcolor colorbox fcolorbox definecolor pagecolor
hypersetup url href nolinkurl hyperlink
geometry newgeometry restoregeometry
graphicspath DeclareGraphicsExtensions
"""

# Names that only exist once a specific package is loaded. Loaded-on-demand
# packages are checked separately, so this mapping doubles as the fix hint.
PACKAGE_COMMANDS = {
    "booktabs": ["toprule", "midrule", "bottomrule", "cmidrule", "addlinespace",
                 "specialrule", "heavyrulewidth", "lightrulewidth"],
    "graphicx": ["includegraphics", "rotatebox", "scalebox", "resizebox",
                 "reflectbox", "graphicspath", "DeclareGraphicsExtensions"],
    "amsmath": ["text", "frac", "dfrac", "tfrac", "binom", "overset",
                "underset", "substack", "eqref", "tag", "notag", "nonumber",
                "intertext", "DeclareMathOperator", "dfrac", "cfrac",
                "operatorname", "boxed", "mathbb", "displaystyle"],
    "amssymb": ["mathbb", "mathfrak", "leqslant", "geqslant", "nleq", "ngeq",
                "therefore", "because", "varnothing", "nexists"],
    "amsthm": ["newtheorem", "theoremstyle", "proof", "qedhere"],
    "hyperref": ["href", "url", "hypersetup", "autoref", "nameref",
                 "hyperref", "phantomsection", "nolinkurl"],
    "cleveref": ["cref", "Cref", "crefrange", "Crefrange", "cpageref"],
    "natbib": ["citep", "citet", "citealt", "citealp", "citeauthor",
               "citeyear", "citepalias"],
    "biblatex": ["parencite", "textcite", "footcite", "printbibliography",
                 "addbibresource", "autocite", "fullcite"],
    "graphics": ["includegraphics", "rotatebox", "scalebox"],
    "subcaption": ["subcaptionbox", "subcaption", "subref"],
    "caption": ["captionsetup", "captionof"],
    "longtable": ["longtable", "endhead", "endfirsthead", "endfoot",
                  "endlastfoot", "LTleft", "LTright"],
    "tabularx": ["tabularx", "newcolumntype"],
    "array": ["newcolumntype", "arraybackslash", "extrarowheight"],
    "xcolor": ["textcolor", "colorbox", "fcolorbox", "definecolor",
               "pagecolor", "color"],
    "geometry": ["geometry", "newgeometry", "restoregeometry"],
    "listings": ["lstinputlisting", "lstinline", "lstset", "lstdefinestyle"],
    "minted": ["minted", "inputminted", "setminted"],
    "todonotes": ["todo", "missingfigure", "listoftodos"],
    "pdfpages": ["includepdf", "includepdfmerge"],
    "float": ["floatstyle", "restylefloat", "newfloat"],
    "siunitx": ["SI", "si", "num", "unit", "sisetup", "qty"],
    "titlesec": ["titleformat", "titlespacing", "titlelabel"],
    "fancyhdr": ["fancyhead", "fancyfoot", "fancyhf", "headrulewidth",
                 "footrulewidth", "lhead", "chead", "rhead", "lfoot",
                 "cfoot", "rfoot"],
    "enumitem": ["setlist", "restartlist"],
    "makecell": ["makecell", "thead", "Xhline", "Xcline"],
    "adjustbox": ["adjustbox", "adjustimage"],
    "threeparttable": ["tnote", "tablenotes"],
    "csquotes": ["enquote", "blockquote", "foreignquote"],
    "microtype": ["microtypesetup", "textls"],
    "lipsum": ["lipsum"],
    "ulem": ["uline", "uuline", "sout", "xout", "uwave"],
    "wrapfig": ["wrapfigure", "wraptable"],
    "lineno": ["linenumbers", "nolinenumbers"],
    "setspace": ["doublespacing", "onehalfspacing", "singlespacing"],
}

# Math-mode only names. Used to say "this belongs inside $...$".
MATH_ONLY = frozenset("""
frac dfrac tfrac cfrac binom choose sqrt sum prod coprod int iint iiint
oint lim limsup liminf sup inf max min argmax argmin log ln exp sin cos tan
cot sec csc arcsin arccos arctan sinh cosh tanh det dim ker deg gcd hom Pr
bmod pmod mod cdot cdots ldots dots vdots ddots times div pm mp ast star
circ bullet oplus ominus otimes oslash odot bigcirc dagger ddagger
leq le geq ge neq ne approx equiv sim simeq cong propto ll gg
in notin ni subset supset subseteq supseteq subsetneq supsetneq
cup cap setminus emptyset varnothing forall exists nexists neg lnot
land lor wedge vee Rightarrow Leftarrow leftrightarrow Leftrightarrow
longrightarrow longleftarrow longleftrightarrow implies impliedby
to gets mapsto infty partial nabla prime backslash
mathbb mathcal mathbf mathrm mathit mathsf mathtt mathfrak mathnormal
boldsymbol bm operatorname text textrm textbf textit textnormal
over atop above overline widehat widetilde hat tilde bar vec dot ddot
underbrace overbrace underbrace stackrel overset underset
left right big Big bigg Bigg bigl bigr Bigl Bigr middle
langle rangle lfloor rfloor lceil rceil vert Vert mid nmid parallel perp
angle triangle square blacksquare Box Diamond star
because therefore qquad quad hspace hfill
displaystyle textstyle scriptstyle scriptscriptstyle
limits nolimits displaylimits
exp log Re Im aleph hbar ell wp imath jmath
nonumber notag tag label eqref
begin end
""".split())

# Names that are legal in text mode and would be wrong inside math.
TEXT_ONLY = frozenset("""
section subsection subsubsection chapter part paragraph
emph textbf textit texttt textsc citation footnote caption
begin end item label ref pageref cite includegraphics
hspace vspace newline linebreak pagebreak newpage clearpage
centering noindent indent
""".split())


def all_known():
    known = set(CORE.split())
    for names in PACKAGE_COMMANDS.values():
        known.update(names)
    known.update(MATH_ONLY)
    known.update(TEXT_ONLY)
    return known


# Commands that exist *only* in that package -- no kernel fallback. Used for
# the `MISSING_PACKAGE` error, which must never fire on a kernel command.
# `PACKAGE_COMMANDS` above is the softer hint table (it also drives the fix
# suggestions); `\frac` lives there under amsmath because that is where authors
# look for it, but it is kernel, so it must not appear here.
STRICT_PACKAGE = {
    "booktabs": ["toprule", "midrule", "bottomrule", "cmidrule",
                 "addlinespace"],
    "graphicx": ["includegraphics", "rotatebox", "scalebox", "resizebox",
                 "reflectbox", "graphicspath"],
    "cleveref": ["cref", "Cref", "crefrange", "Crefrange", "cpageref"],
    "natbib": ["citep", "citet", "citealt", "citealp", "citepalias"],
    "biblatex": ["parencite", "textcite", "footcite", "printbibliography",
                 "addbibresource", "autocite", "fullcite"],
    "hyperref": ["href", "hypersetup", "autoref", "phantomsection",
                 "nolinkurl"],
    "subcaption": ["subcaptionbox", "subcaption", "subref"],
    "caption": ["captionsetup", "captionof"],
    "longtable": ["longtable", "endhead", "endfirsthead", "endlastfoot"],
    "tabularx": ["tabularx"],
    "array": ["newcolumntype", "arraybackslash", "extrarowheight"],
    "xcolor": ["textcolor", "colorbox", "fcolorbox", "definecolor",
               "pagecolor"],
    "geometry": ["geometry", "newgeometry", "restoregeometry"],
    "listings": ["lstinputlisting", "lstinline", "lstset",
                 "lstdefinestyle"],
    "minted": ["inputminted", "setminted"],
    "todonotes": ["missingfigure", "listoftodos"],
    "pdfpages": ["includepdf", "includepdfmerge"],
    "float": ["floatstyle", "restylefloat", "newfloat"],
    "siunitx": ["qty", "sisetup", "SI"],
    "titlesec": ["titleformat", "titlespacing", "titlelabel"],
    "fancyhdr": ["fancyhead", "fancyfoot", "fancyhf", "lhead", "chead",
                 "rhead", "lfoot", "cfoot", "rfoot"],
    "enumitem": ["setlist", "restartlist"],
    "makecell": ["makecell", "thead"],
    "adjustbox": ["adjustbox", "adjustimage"],
    "threeparttable": ["tnote", "tablenotes"],
    "csquotes": ["enquote", "blockquote", "foreignquote"],
    "ulem": ["uline", "uuline", "sout", "xout", "uwave"],
    "wrapfig": ["wrapfigure", "wraptable"],
    "lineno": ["linenumbers", "nolinenumbers"],
    "setspace": ["doublespacing", "onehalfspacing"],
    "amsmath": ["operatorname", "eqref", "substack", "intertext", "boxed",
                "overset", "underset", "dfrac", "tfrac", "cfrac", "binom"],
    "amssymb": ["mathbb", "mathfrak", "leqslant", "geqslant", "varnothing",
                "nexists"],
}


def strict_package_for(cmd):
    for pkg, names in sorted(STRICT_PACKAGE.items()):
        if cmd in names:
            return pkg
    return None


KNOWN = all_known()


def package_for(cmd):
    """Which package provides `cmd`, or None."""
    for pkg, names in sorted(PACKAGE_COMMANDS.items()):
        if cmd in names:
            return pkg
    return None


def _distance_one(a, b):
    """True if a and b differ by one insertion, deletion or substitution."""
    la, lb = len(a), len(b)
    if la == lb:
        diff = 0
        for x, y in zip(a, b):
            if x != y:
                diff += 1
                if diff > 1:
                    return False
        return diff == 1
    if abs(la - lb) != 1:
        return False
    if la > lb:
        a, b = b, a
    i = j = 0
    skipped = False
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        if skipped:
            return False
        skipped = True
        j += 1
    return True


def near_misses(cmd, limit=3):
    """Known command names one edit away -- i.e. what the author meant."""
    if len(cmd) < 4:
        return []
    hits = [k for k in KNOWN if _distance_one(cmd, k)]
    hits.sort(key=lambda s: (len(s) != len(cmd), s))
    return hits[:limit]
