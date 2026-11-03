/* Keep LaTeX out of markdown's hands.
 *
 * Reported with a page of real formulas, "部分成功": some rendered, some came out as
 * source. marked runs before KaTeX, and markdown ate the maths on the way through —
 *
 *   -\mathbb{E}_{y\sim q_\theta}\Big[…      →   -\mathbb{E}<em>{y\sim q</em>\theta}\Big[…
 *   q_\theta(v\mid y_{<t})\,g(…)            →   q_\theta(v\mid y_{<t}),g(…)
 *
 * a PAIR of underscores is emphasis, and `\,` is an escaped comma. A formula without
 * either survives, which is exactly why it looked random. Collapsing newlines inside
 * $$…$$ (the old pre-step) never addressed this.
 *
 * So the delimiters are claimed as marked TOKENS instead: inside a token, markdown does
 * nothing, and — the part a hand-rolled placeholder pass gets wrong — code spans and
 * fenced blocks still win, because marked tokenises those first. `$x_1$` inside
 * backticks stays `$x_1$`.
 *
 * The renderer writes the delimiters back out with the body HTML-escaped, so the KaTeX
 * auto-render pass that already runs over the DOM is unchanged: it finds $$…$$ / $…$ in
 * the text, exactly as before, but now the text is what the model actually wrote.
 *
 * ONE file, loaded by both pages. The markdown pipeline is duplicated between
 * index.html and view.html, and a fix that has to be made twice is a fix that will be
 * made once (a missing URL_RE blanked the viewer that way).
 */
(function () {
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const escAttr = (s) => esc(s).replace(/"/g, "&quot;");
  // The tokeniser hands the TeX over in an attribute and the page renders exactly these
  // spans — nothing re-scans the finished HTML for dollar signs. That scan is how
  // "一杯 $5,一份 $6" came out as "一杯 5,一份5,一份 5,一份6": KaTeX's auto-render pass
  // has no rule against a space inside the delimiters, so it read the text BETWEEN two
  // prices as a formula. Deciding what is math in one place is the whole point.
  // The span carries the TeX twice: in the attribute (what KaTeX renders) and as its
  // own text (what you see until then). An EMPTY span was a worse failure than the bug
  // it replaced — a table of formulas came out as a table of blank cells, where before
  // an unrendered formula at least showed its source. KaTeX's render() replaces the
  // content, so nothing is duplicated once it lands.
  const mathSpan = (tex, display) => {
    const d = display ? "$$" : "$";
    return '<span class="cc-math" data-display="' + (display ? "1" : "0") +
           '" data-tex="' + escAttr(tex) + '">' + esc(d + tex + d) + "</span>";
  };

  window.ccMathExtension = {
    extensions: [
      {
        name: "ccMathBlock",
        level: "block",
        start(src) {
          // A LINE-START delimiter only. marked uses this to decide where a paragraph
          // might end — `cutSrc = src.substring(0, startIndex + 1)` — so pointing at a
          // `$$` in the middle of a sentence CUTS THE SENTENCE there, and the two halves
          // come back as separate lines (with breaks:true, as <br>). That is how
          // "单独成行用 $$..$$。" turned into "单独成行用<br>$$..<br>$$。".
          const m = /(^|\n)[ \t]*(\$\$|\\\[)/.exec(src);
          return m ? m.index + (m[1] ? 1 : 0) : undefined;
        },
        tokenizer(src) {
          // Both display forms KaTeX is configured for. `\[ … \]` needs protecting as
          // much as $$…$$ and for a sharper reason: markdown reads `\[` as an ESCAPED
          // bracket and drops the backslash, so the delimiter itself disappears and
          // KaTeX never sees any math there at all.
          // The closing delimiter must END A LINE. That is the convention anyway
          // ("单独成行用 $$..$$"), and without it a `$$` written INSIDE a sentence finds
          // a partner further down the document: in a message that merely mentions the
          // syntax ("行内用 $..$,单独成行用 $$..$$。"), the `$$` before `。` paired with
          // the `$$` that opened the next equation. Everything between was swallowed as
          // one formula (KaTeX: "Can't use function '$' in math mode") and the real
          // equation lost its opening delimiter — three broken formulas from one
          // sentence about formulas.
          let m = /^\$\$[ \t]*\n([\s\S]+?)\n[ \t]*\$\$[ \t]*(?:\n+|$)/.exec(src);   // $$ on its own lines
          if (!m) m = /^\$\$([^\n]+?)\$\$[ \t]*(?:\n+|$)/.exec(src);                     // …or all on one line
          if (m) return { type: "ccMathBlock", raw: m[0], text: m[1], d: "$$" };
          m = /^\\\[[ \t]*\n?([\s\S]+?)\n?[ \t]*\\\][ \t]*(?:\n+|$)/.exec(src);
          if (m) return { type: "ccMathBlock", raw: m[0], text: m[1], d: "\\[" };
        },
        // The newlines inside display math are collapsed HERE, where the block is known
        // to be math: with breaks:true marked turns them into <br>, which splits $$…$$
        // across text nodes and leaves KaTeX unable to pair the delimiters. LaTeX treats
        // a newline as whitespace, so nothing is lost.
        renderer(t) { return "<p>" + mathSpan(t.text.replace(/\s*\n\s*/g, " "), true) + "</p>\n"; },
      },
      {
        name: "ccMathInline",
        level: "inline",
        start(src) {
          let i = -1;
          for (const d of ["$", "\\(", "\\["]) {
            const j = src.indexOf(d);
            if (j >= 0 && (i < 0 || j < i)) i = j;
          }
          return i < 0 ? undefined : i;
        },
        tokenizer(src) {
          // No space just inside the delimiters, so "$5 and $6" is money, not math; and
          // `\$` stays escaped. One line only — an unclosed `$` must not swallow the
          // rest of the paragraph.
          // `$$…$$` inside a line: display math, same as KaTeX would read it. Tried
          // FIRST so the single-$ rule cannot claim half of it.
          let m = /^\$\$([^\n]+?)\$\$/.exec(src);
          if (m) return { type: "ccMathInline", raw: m[0], text: m[1], d: "\\[" };
          m = /^\$(?!\s)((?:\\.|[^$\n])+?)(?<!\s)\$/.exec(src);
          if (m) return { type: "ccMathInline", raw: m[0], text: m[1], d: "$" };
          m = /^\\\(([\s\S]+?)\\\)/.exec(src);          // …and the \( … \) form
          if (m) return { type: "ccMathInline", raw: m[0], text: m[1], d: "\\(" };
          // `\[ … \]` mid-sentence. The block tokeniser only fires at the start of a
          // block, and a model writing display math inside a paragraph is common enough
          // that leaving it to markdown means losing the delimiter (it reads `\[` as an
          // escaped bracket). KaTeX renders this form as display wherever it finds it.
          m = /^\\\[([\s\S]+?)\\\]/.exec(src);
          if (m) return { type: "ccMathInline", raw: m[0], text: m[1], d: "\\[" };
        },
        renderer(t) { return mathSpan(t.text, t.d === "\\["); },   // \[ … \] is display, even inline
      },
    ],
  };

  // Render the spans the tokeniser left behind. `katex` is the core library (NOT the
  // auto-render contrib, which is what used to scan for delimiters). Returns how many
  // were rendered; already-rendered ones are skipped, so calling it again after new
  // messages arrive is safe and cheap.
  window.ccRenderMathIn = function (root, katex) {
    if (!root || !katex || typeof katex.render !== "function") return 0;
    const nodes = root.querySelectorAll("span.cc-math:not([data-done])");
    nodes.forEach((el) => {
      el.setAttribute("data-done", "1");
      const tex = el.getAttribute("data-tex") || "";
      try {
        katex.render(tex, el, { displayMode: el.getAttribute("data-display") === "1",
                                throwOnError: false });
      } catch (e) {
        // Broken LaTeX shows as its own source rather than an empty gap.
        el.textContent = tex;
      }
    });
    return nodes.length;
  };
  window.ccHasMath = (root) => !!(root && root.querySelector("span.cc-math"));

  // Registered here too, so a page only has to load this file. Idempotent: marked.use
  // appends extensions, and registering the same pair twice would double-render.
  window.ccUseMathExtension = function (marked) {
    if (!marked || typeof marked.use !== "function" || marked.__ccMath) return false;
    try {
      marked.use(window.ccMathExtension);
      marked.__ccMath = true;
      return true;
    } catch (e) {
      // A marked build without the extension API: leave it alone rather than break
      // every message. Formulas then behave as they did before this file existed.
      console.warn("md-math: marked.use failed, falling back", e);
      return false;
    }
  };
})();
