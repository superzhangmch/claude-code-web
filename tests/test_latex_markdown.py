#!/usr/bin/env python3
"""LaTeX must reach KaTeX as written — markdown runs first, and it was eating it.

Reported with a page of real derivation ("以上的latex 渲染失败啊. 部分成功"). Run the
page's own marked over it and the reason is plain:

    -\\mathbb{E}_{y\\sim q_\\theta}\\Big[…     →   -\\mathbb{E}<em>{y\\sim q</em>\\theta}\\Big[…
    q_\\theta(v\\mid y_{<t})\\,g(…)           →   q_\\theta(v\\mid y_{<t}),g(…)

A PAIR of underscores is emphasis and `\\,` is an escaped comma, so a formula carrying
either came out mangled while one without them rendered fine — which is why it looked
random rather than broken.

The fix claims the delimiters as marked TOKENS (static/md-math.js), so markdown does
nothing inside them, while code spans and fences still win because marked tokenises
those first — `$x_1$` in backticks stays literal. This drives the REAL extension and the
REAL vendored marked under node.

    python3 tests/test_latex_markdown.py      # exit 0 = pass  (needs `node`)
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


JS = r"""
const { createRequire } = require("module");
const _fails = [];
function check(name, cond, detail) {
  console.log((cond ? "  ok  " : "  FAIL") + "  " + name + (detail ? "  [" + String(detail).slice(0, 110) + "]" : ""));
  if (!cond) _fails.push(name);
}
// the page's own two files, loaded the way the page loads them
const { marked } = require("__ROOT__/static/vendor/marked.min.js");
global.window = {};
require("__ROOT__/static/md-math.js");
marked.setOptions({ gfm: true, breaks: true });
const used = window.ccUseMathExtension(marked);
check("the extension registers against the vendored marked", used === true, String(used));
check("...and registering twice is refused (it would double-render)",
      window.ccUseMathExtension(marked) === false);

// The message as it was actually sent.
const SRC = [
  "$$",
  "(26)\\quad -\\mathbb{E}_{y\\sim q_\\theta}\\Big[\\sum_t \\sum_v q_\\theta(v\\mid y_{<t})\\Big(\\log\\frac{p(v\\mid y_{<t})}{q_\\theta(v\\mid y_{<t})}-1\\Big)\\nabla\\log q_\\theta(v\\mid y_{<t})\\Big]",
  "$$",
  "",
  "外层的 $y$ 只用到前缀 $y_{<t}$;内层的 $v$ 是新的积分变量。",
  "",
  "$$",
  "\\mathbb{E}_y\\big[g(y_{<t},y_t)\\big]=\\mathbb{E}_y\\Big[\\sum_v q_\\theta(v\\mid y_{<t})\\,g(y_{<t},v)\\Big]",
  "$$",
  "",
  "普通文本里的 _强调_ 要照常,`代码里的 $x_1$` 不能动。",
  "",
  "```python",
  "cost = 3  # $5 each, x_1 * x_2",
  "```",
  "",
  "一杯 $5,一份 $6,不是公式。",
].join("\n");
const html = marked.parse(SRC);

console.log("=== what markdown used to eat ===");
check("no emphasis is stolen from inside a formula", !/<em>[^<]*\\/.test(html),
      (html.match(/<em>[^<]*\\[^<]*<\/em>/) || [""])[0]);
check("...so q_\\theta arrives as written", html.includes("q_\\theta(v\\mid"),
      html.slice(html.indexOf("mathbb"), html.indexOf("mathbb") + 60));
check("...and \\, keeps its backslash", html.includes("\\,g(y_"),
      html.includes(",g(y_") && !html.includes("\\,g(y_") ? "backslash gone" : "");
// The TeX now travels in an attribute and the page renders exactly these spans, so
// nothing re-scans finished HTML for dollar signs (that scan is what ate prices).
const spans = [...html.matchAll(/<span class="cc-math" data-display="([01])" data-tex="([^"]*)">([\s\S]*?)<\/span>/g)];
check("...and each display block became one math span",
      spans.filter(m => m[1] === "1").length === 2, String(spans.length) + " spans");
check("...carrying the TeX verbatim, newlines collapsed, no <br>",
      spans[0] && spans[0][2].includes("q_\\theta(v\\mid y_{&lt;t})") && !/<br>/.test(spans[0][2]),
      spans[0] && spans[0][2].slice(0, 70));
check("inline math became inline spans",
      spans.filter(m => m[1] === "0").length >= 3, String(spans.filter(m => m[1] === "0").length));
// The guarantee that keeps prices safe is not "no $ in the HTML" — the spans carry
// their own source so an unrendered formula stays readable. It is that NOTHING
// re-scans the finished HTML: the auto-render contrib is no longer loaded at all, and
// KaTeX is handed the spans one by one.
check("...and the page renders those spans instead of scanning for delimiters",
      "ccRenderMathIn" in window && typeof window.ccRenderMathIn === "function");

console.log("=== a sentence that MENTIONS the syntax is not a formula ===");
// The message that broke it was the one declaring the convention: "行内用 $..$,单独成行用
// $$..$$。". Two separate faults fired on that one line.
const meta = marked.parse([
  "好的,以后公式统一用 LaTeX:行内用 $..$,单独成行用 $$..$$。这条已经记进记忆。",
  "",
  "$$",
  "(26)\\quad -\\mathbb{E}_{y\\sim q_\\theta}\\Big[\\sum_t x\\Big]",
  "$$",
  "",
  "外层的 $y$ 只用到前缀 $y_{<t}$。",
].join("\n"));
// 1. The block matcher paired the `$$` before `。` with the `$$` that OPENED the next
//    equation, swallowing the prose between them (KaTeX: "Can't use function '$' in
//    math mode") and leaving the equation without its delimiter.
check("the prose between two formulas is not swallowed as one",
      !/data-tex="[^"]*这条已经记进记忆/.test(meta),
      (meta.match(/data-tex="[^"]{0,60}/) || [""])[0]);
check("...and the equation itself arrives whole",
      /data-display="1" data-tex="\(26\)\\quad -\\mathbb\{E\}_\{y\\sim q_\\theta\}/.test(meta), meta.slice(0, 200));
// 2. marked cuts a paragraph at whatever index a block extension's start() reports
//    (`cutSrc = src.substring(0, startIndex + 1)`), so reporting a mid-sentence `$$`
//    split the sentence in two — "单独成行用<br>$$..<br>$$。" on screen.
check("the sentence is not cut in half by the block hook",
      !/单独成行用<br>/.test(meta) && meta.includes("这条已经记进记忆"), meta.slice(0, 160));
check("...because a mid-sentence $$ is display math, handled INLINE instead",
      /,单独成行用 <span class="cc-math" data-display="1" data-tex="\.\."/.test(meta), meta.slice(0, 200));

console.log("=== an unrendered formula must still be readable ===");
// Reported: with the LaTeX switch OFF a table of formulas came out as a table of BLANK
// cells ("latex 关的时候, 没内容. turn on 才显示"). Moving the TeX into an attribute
// turned "KaTeX has not run" from "you see the source" into "you see nothing" — worse
// than the bug being fixed. The span therefore carries its own source as text; KaTeX's
// render() replaces the content when it does run.
const tbl = marked.parse("| 轨迹 | 概率 $q(y)$ |\n|---|---|\n| $aa$ | $0.7\\times0.4=0.28$ |");
check("a formula in a table still ships its source as text",
      tbl.includes('data-tex="aa">$aa$</span>'), (tbl.match(/<td>.*?<\/td>/) || [""])[0]);
const disp = marked.parse("$$\na_1\n$$");
check("...display math too", /data-display="1"[^>]*>\$\$[^<]*a_1[^<]*\$\$<\/span>/.test(disp), disp);
check("...so nothing is invisible before KaTeX loads (or if it never does)",
      !/data-tex="[^"]*"><\/span>/.test(tbl), "an empty span shipped");

console.log("=== and what it must still do ===");
check("ordinary _强调_ is still emphasis", /<em>强调<\/em>/.test(html));
check("a code SPAN is untouched", html.includes("<code>代码里的 $x_1$</code>"),
      (html.match(/<code>[^<]*<\/code>/) || [""])[0]);
check("a fenced block is untouched",
      html.includes("$5 each, x_1 * x_2") && !/<em>/.test(html.split("<pre>")[1] || ""));
// "$5 … $6" is money: a space just inside the delimiter disqualifies it, which is the
// one rule that keeps prices out of maths.
check("prices are not read as a formula", !/\$5,一份 \$6/.test(html) === false
      || html.includes("一杯 $5,一份 $6"), html.slice(html.lastIndexOf("一杯"), html.lastIndexOf("一杯") + 40));

console.log("=== prices are text, and stay text ===");
// The reason the delimiters no longer survive into the HTML at all: KaTeX's auto-render
// pass had no rule against a space inside them, so "一杯 $5,一份 $6" rendered as
// "一杯 5,一份5,一份 5,一份6" — it read the gap BETWEEN two prices as a formula.
const money = marked.parse("一杯 $5,一份 $6 不是公式。");
check("no span is produced for prices", !money.includes("cc-math"), money);
check("...and the text is left exactly as written", money.includes("一杯 $5,一份 $6"), money);

console.log("=== the shapes KaTeX also accepts ===");
const h2 = marked.parse("块级 \\[a_1+b_2\\] 和行内 \\(c_3\\) 也不能被啃。\n\n$$\na_1 \\\\ b_2\n$$");
// Not just the body: markdown reads `\[` as an escaped bracket and DROPS the
// backslash, so the delimiter vanishes and KaTeX finds no math there at all. The first
// version of this fix only protected $…$ and this is what it left behind.
check("\\[ … \\] is taken as DISPLAY math, wherever it sits",
      /data-display="1" data-tex="a_1\+b_2"/.test(h2), h2);
check("...and \\( … \\) as inline", /data-display="0" data-tex="c_3"/.test(h2), h2);
check("a line break INSIDE display math survives as \\\\",
      h2.includes("a_1 \\\\ b_2") || h2.includes("a_1 \\\\\\\\ b_2"), h2);

console.log(_fails.length ? "\nFAILED: " + _fails.join(", ") : "\nall pass");
process.exit(_fails.length ? 1 : 0);
"""


def main():
    node = shutil.which("node")
    if not node:
        print("SKIP: needs node"); return 0

    print("=== both pages load the one file, and nothing pre-chews the text ===")
    idx = open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8").read()
    view = open(os.path.join(ROOT, "static", "view.html"), encoding="utf-8").read()
    for name, src in (("index.html", idx), ("view.html", view)):
        check(f"{name} loads /static/md-math.js", "/static/md-math.js" in src)
        check(f"...and registers it", "ccUseMathExtension" in src)
        # The old pre-pass ran a greedy regex over the RAW message, outside any knowledge
        # of where math was; the tokeniser does it where the block is known to be math.
        check(f"...and no longer pre-chews $$ in the raw text",
              "replace(/\\$\\$[\\s\\S]*?\\$\\$/g" not in src, name)
    for name, src in (("index.html", idx), ("view.html", view)):
        # The delimiter SCAN is what ate prices; it must be gone from both pages.
        check(f"{name} no longer loads the auto-render contrib",
              "auto-render.min.js" not in src)
        check(f"...and renders the tokeniser's spans instead", "ccRenderMathIn" in src)

    # The block hook must report only LINE-START delimiters (see above).
    mm = open(os.path.join(ROOT, "static", "md-math.js"), encoding="utf-8").read()
    check("the block start() anchors to a line start",
          "/(^|\\n)[ \\t]*(\\$\\$|\\\\\\[)/" in mm, "a mid-sentence $$ would cut the paragraph")

    # A folded message (your own long requests fold in the middle) REBUILDS its node on
    # every expand/collapse, so each toggle makes fresh math spans. Reported with an
    # expanded quote showing "$$\mathbb E\big[r_t\cdot…$$" verbatim while every other
    # message rendered: the per-element "already rendered" flag survived the rebuild.
    fold = idx[idx.index("function userFold"):idx.index("function renderMarkdown")]
    check("a fold toggle re-renders the math it just rebuilt",
          "delete md.dataset.mathDone;" in fold and "autoRenderMath(md, null)" in fold)
    guard = idx[idx.index("function autoRenderMath(mdEl, roleEl)"):][:420]
    check("...and 'already done' means every span, not merely this node",
          'querySelector("span.cc-math:not([data-done])")' in guard, guard[:120])

    deploy = os.path.expanduser("~/bin/cc-web-deploy")
    if os.path.exists(deploy):
        check("the deploy list ships it (a host without it loses every formula)",
              "static/md-math.js" in open(deploy, encoding="utf-8").read())

    with tempfile.NamedTemporaryFile("w", suffix=".cjs", delete=False, encoding="utf-8") as fh:
        fh.write(JS.replace("__ROOT__", ROOT)); path = fh.name
    try:
        r = subprocess.run([node, path], capture_output=True, text=True)
        print(r.stdout.rstrip())
        if r.returncode and r.stderr:
            print(r.stderr[:1200])
        return 1 if (r.returncode or _fails) else 0
    finally:
        os.unlink(path)


if __name__ == "__main__":
    sys.exit(main())
