#!/usr/bin/env python3
"""Quoting or copying a rendered formula must give back the LaTeX that was written.

Reported: "引用 feature, 当引文中有渲染了的 latex 的时候, 填充到input 框里的内容, 公式部分
被拆散了." KaTeX renders each formula twice — an HTML glyph layer for the eye and a
MathML layer for accessibility, with the TeX in an <annotation> — so the plain text of a
selection over it reads like "q(y)q(y)q(y)". That is what went into the composer, and
what the browser's own ⌘C put on the clipboard.

The spans still carry their source (data-tex, see static/md-math.js), so the selection is
WALKED rather than stringified: every span becomes `$tex$` / `$$tex$$` and the rest of
the text is untouched. One helper, used by both paths.

The message-level ⧉ button was never affected — it reads b.text and has never looked at
the DOM — and this test pins that too, since "copy gives you the source" should not
depend on which copy you used.

    python3 tests/test_quote_copy_math.py      # exit 0 = pass  (needs `node`)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "static", "index.html")
_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


# The behaviour runs in a REAL browser: a Range over rendered KaTeX is the whole
# subject, and that is not something to approximate.
FIXTURE = """
  <div id="t-probe"><p id="p1">外层的 <span class="cc-math" data-display="0" data-tex="y_{&lt;t}"><span
  class="katex"><span class="katex-mathml">y&lt;t</span><span class="katex-html">y&lt;t</span></span></span>
  只用到前缀,其中 <span class="cc-math" data-display="1" data-tex="\\sum_t q_\\theta(v)"><span
  class="katex">∑tq(v)∑tq(v)</span></span> 是求和。</p></div>
"""


def main():
    src = open(INDEX, encoding="utf-8").read()

    print("=== one helper, used by both paths ===")
    check("the quote builds its text from the range, not from String(selection)",
          "rangeToText(sel.getRangeAt(0))" in src)
    check("...and the browser's own copy goes through the same helper",
          'document.addEventListener("copy"' in src and "rangeToText(range)" in src)
    check("...which only steps in where there is math to recover",
          'el.closest("span.cc-math")' in src and "clipboardData.setData" in src)
    # The message-level button never had this problem; make sure it stays that way.
    raw = src[src.index("function rawTextFor"):][:400]
    check("the ⧉ button still copies b.text, never the DOM",
          'b.kind === "text" || b.kind === "thinking") return b.text' in raw
          and "textContent" not in raw)
    check("...and the quote falls back to the plain selection if anything throws",
          "catch { t = String(sel).trim(); }" in src)

    print("=== the readable switch ===")
    # The ordinary click must stay SYNCHRONOUS: making every handler async deferred
    # filling the composer by a microtask, which the smoke test caught as an empty box.
    check("a click that needs no conversion is not deferred",
          "function selWantsReadable()" in src
          and src.count("if (selWantsReadable()) {") == 2)
    check("it is a checkbox that governs all four actions, not a fifth button",
          'id="sel-readable-chk"' in src and src.count("selTextMaybeReadable()") >= 2
          and 'id="sel-readable"' not in src)
    check("...shown only when the SELECTION carries a formula",
          'selReadableWrap.style.display = math ? "" : "none"' in src
          and "const selHasMath = () =>" in src and "r.cloneContents().querySelector" in src)
    # CHECKED by default: what you quote or copy should read like the formula on the
    # screen. `!== "0"` and not `=== "1"`, so an untouched browser gets it ON and only an
    # explicit untick turns it off — and that untick is remembered.
    check("...checked by default, and the choice is remembered",
          'localStorage.getItem(RD_KEY) !== "0"' in src
          and 'localStorage.setItem(RD_KEY, selReadableChk.checked ? "1" : "0")' in src)
    rb = src[src.index('async function selTextMaybeReadable'):][:1800]
    # The lesson llm-chat paid for (its commit "去掉假转化"): a readable copy that
    # quietly falls back to raw LaTeX is indistinguishable from a working one.
    check("a conversion failure does NOTHING and says so",
          rb.count("没能转换,所以什么都没做") == 2 and "return null;" in rb,
          "a silent fall back to raw LaTeX is indistinguishable from success")
    check("...and the converter is vendored, not fetched from a CDN",
          'L2R_SRC = "/static/vendor/latex2readable.js"' in src
          and "cdn" not in src[src.index("const L2R_SRC"):src.index("const selHasMath")].lower())
    # Warmed when the bar shows over math AND the switch is on — Safari revokes the
    # clipboard permission if the write happens after a network await, and there is no
    # reason to fetch 62KB for someone who never ticks it.
    check("...warmed when the bar appears over math with the switch on",
          "if (math && selReadableChk.checked) loadL2R().catch(() => {});" in src
          and "if (selReadableChk.checked) loadL2R().catch(() => {});" in src)
    check("...and a load failure is not cached for ever",
          "_l2rP.catch(() => { _l2rP = null; });" in src)
    vendored = os.path.join(ROOT, "static", "vendor", "latex2readable.js")
    check("the file is actually in the tree", os.path.exists(vendored)
          and os.path.getsize(vendored) > 10000, str(os.path.getsize(vendored)) if os.path.exists(vendored) else "missing")
    dep = os.path.expanduser("~/bin/cc-web-deploy")
    if os.path.exists(dep):
        check("...and the deploy list ships it",
              "static/vendor/latex2readable.js" in open(dep, encoding="utf-8").read())

    if not (shutil.which("geckodriver") and shutil.which("firefox")):
        print("SKIP (behaviour): needs geckodriver + firefox")
        print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
        return 1 if _fails else 0
    m = re.search(r"\n  (function rangeToText\(range, conv\) \{.*?\n  \})\n", src, re.S)
    if not m:
        check("could extract rangeToText from the page", False)
        print("\nFAILED: " + ", ".join(_fails)); return 1

    sys.path.insert(0, os.path.join(ROOT, "tests"))
    from test_ui_smoke import Driver
    import socket, subprocess as sp, time, urllib.request

    def free_port():
        s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

    uvicorn = next((c for c in (os.path.join(ROOT, ".venv/bin/uvicorn"),
                                os.path.expanduser("~/claude-code-web/.venv/bin/uvicorn"))
                    if os.path.exists(c)), shutil.which("uvicorn"))
    if not uvicorn:
        print("SKIP (behaviour): no uvicorn")
        print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
        return 1 if _fails else 0
    home = tempfile.mkdtemp(prefix="ccweb-quote-")
    os.makedirs(os.path.join(home, ".claude"))
    open(os.path.join(home, ".claude", "cc_web.conf"), "w").write("token=t\n")
    port, wd = free_port(), free_port()
    base = f"http://127.0.0.1:{port}"
    srv = sp.Popen([uvicorn, "cc_web:app", "--app-dir", ROOT, "--host", "127.0.0.1",
                    "--port", str(port), "--log-level", "warning"],
                   env=dict(os.environ, HOME=home, CC_WEB_TOKEN="t"),
                   stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    gecko = sp.Popen(["geckodriver", "--port", str(wd)], stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    drv = None
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(base + "/healthz", timeout=1); break
            except Exception:
                try:
                    urllib.request.urlopen(base + "/", timeout=1); break
                except Exception:
                    time.sleep(0.25)
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{wd}/status", timeout=2); break
            except Exception:
                time.sleep(0.25)
        drv = Driver(wd, width=1100, height=800)
        drv.go(base + "/?token=t")                      # any page on the origin: we need a DOM
        drv.wait("document.body ? 1 : 0", tries=60)
        drv.js("document.body.insertAdjacentHTML('beforeend', " + json.dumps(FIXTURE) + "); return 1;")
        drv.js(m.group(1) + "\nwindow.__rangeToText = rangeToText; return 1;")

        print("=== a selection over rendered math ===")
        out = drv.js("""
          const p = document.getElementById('p1');
          const r = document.createRange(); r.selectNodeContents(p);
          return window.__rangeToText(r);
        """)
        check("the inline formula comes back as its source", "$y_{<t}$" in out, out)
        check("...and the display one with $$", "$$\\sum_t q_\\theta(v)$$" in out, out)
        check("...the prose around it is untouched",
              "外层的" in out and "只用到前缀" in out and "是求和" in out, out)
        # The symptom: KaTeX renders twice (glyphs + MathML), so both land in textContent.
        check("...and none of KaTeX's own output leaks in", "∑tq(v)" not in out, out)

        print("=== 复制readable: the same selection, as Unicode ===")
        # A second ACTION, not a mode on 复制: one result goes back to a model (LaTeX
        # round-trips), the other into a document (Unicode reads). The converter is
        # vendored and only ever sees the FORMULA — prose never passes through it, so it
        # cannot mangle a sentence, a price or a path.
        drv.js("""
          const s = document.createElement('script');
          s.src = '/static/vendor/latex2readable.js';
          document.head.appendChild(s);
          return 1;
        """)
        conv_ok = "missing"
        for _ in range(40):
            conv_ok = drv.js("return typeof window.latex2readable;")
            if conv_ok == "function":
                break
            time.sleep(0.25)
        check("the converter is served from this host, not a CDN", conv_ok == "function", str(conv_ok))
        out3 = drv.js(r"""
          const p = document.getElementById('p1');
          const r = document.createRange(); r.selectNodeContents(p);
          const one = (tex, display) => {
            const out = window.latex2readable(tex, { stripText: true, transMatrix: true });
            return display ? "\n" + out.text + "\n" : out.text;
          };
          return window.__rangeToText(r, one);
        """)
        check("the formula comes out as readable Unicode", ("∑" in out3 or "q_θ" in out3), out3)
        check("...with no LaTeX left in it", "\\sum" not in out3 and "$" not in out3, out3)
        check("...and the prose is still the prose",
              "外层的" in out3 and "是求和" in out3, out3)

        print("=== a selection that starts INSIDE a formula ===")
        out2 = drv.js("""
          const p = document.getElementById('p1');
          const inner = p.querySelector('span.cc-math .katex-html') || p.querySelector('span.cc-math .katex');
          const r = document.createRange();
          r.setStart(inner.firstChild || inner, 0);
          r.setEndAfter(p.lastChild);
          const before = document.getSelection().rangeCount;
          const txt = window.__rangeToText(r);
          return { txt, rangesUntouched: document.getSelection().rangeCount === before };
        """)
        check("dragging from the middle of an equation still yields the whole formula",
              "$y_{<t}$" in out2["txt"], out2["txt"])
        check("...and the user's own selection is left alone", out2["rangesUntouched"])
    finally:
        if drv:
            drv.quit()
        gecko.terminate(); srv.terminate()
        for pr in (gecko, srv):
            try: pr.wait(timeout=5)
            except Exception: pr.kill()

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
