#!/usr/bin/env python3
"""Two additions to a message: ↗ after a file path, and `#1234` as a link.

Both exist because the thing you want next was two taps away. A path in an answer meant
opening the 🔗 popup and finding it in the list; a `#1234` meant selecting it, switching
tabs and pasting. Now the path carries a superscript ↗ straight to
/api/fs/file?path=…&token=… and the reference carries a link — IF the conf says where
references point (`issue_link=…/{#N}`). Unset is the default and changes nothing: on a
machine with no tracker a bare number means nothing in particular.

What has to be right, and is therefore driven here rather than eyeballed:

  * the path text is NOT touched. People copy those. The arrow is a sibling, and at the
    end of an inline `code` it goes OUTSIDE the grey box instead of inside it.
  * a directory gets no arrow (/api/fs/file answers 403), nor does anything in a fenced
    block (one diff mentions twenty paths), nor a path that is already a link.
  * `#1234` only when it stands alone: not a hex colour, not `v1.2#3`, not inside code.

The two passes are lifted out of static/index.html and run against a REAL DOM (a browser
tab, because TreeWalker and DocumentFragment are the whole mechanism here), so what is
asserted is the shipped code. The wiring — that renderMarkdown ends by calling both — is
checked against the source, since that is what it is.

    python3 tests/test_msg_links.py      # exit 0 = pass  (skips without firefox)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "static", "index.html")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


def free_port():
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


def extract(src, pat, what):
    m = re.search(pat, src, re.S)
    if not m:
        check(f"could extract {what} from static/index.html", False)
        return None
    return m.group(1)


def main():
    src = open(INDEX, encoding="utf-8").read()

    print("=== the renderer ends by running both passes ===")
    # Either call missing means the feature exists and does nothing, which is the hardest
    # kind of broken to notice.
    tail = src[src.index("function renderMarkdown(text)"):]
    tail = tail[:tail.index("return tmp.innerHTML;") + 30]
    check("renderMarkdown calls linkifyRefs(tmp) then markPathLinks(tmp)",
          tail.index("linkifyRefs(tmp)") < tail.index("markPathLinks(tmp)") < tail.index("return tmp.innerHTML"))
    check("...and the template is read from the server, not hardcoded",
          '"issue_link"' in open(os.path.join(ROOT, "cc_web.py"), encoding="utf-8").read()
          and "d.issue_link" in src)

    # Lifted, never retyped: this test used to carry its own copy of URL_RE, which went
    # on passing after the shipped one was fixed.
    urlpass = extract(src, r"\n    (const walker = document\.createTreeWalker\(tmp.*?\n    \})\n    linkifyRefs",
                      "the URL linkifier")
    pieces = [extract(src, r'\n  (const URL_HOSTPATH = .*?const URL_RE = [^\n]*\n)', "the URL pattern"),
              extract(src, r'\n  (const PATH_SEG = .*?\n  function absPathFor\(p\) \{.*?\n  \}\n)',
                      "the path pattern and absPathFor"),
              extract(src, r'\n  (function mkPendingPathBadge\(rel\) \{.*?\n  function fixRelBadges\(\) \{.*?\n  \})\n',
                      "the pending badge and its fixer"),
              extract(src, r'\n  (const PRE_LIST_MAX = .*?\n  function preIsPathList\(pre\) \{.*?\n  \})\n',
                      "the fenced-block rule"),
              extract(src, r'\n  (function mkPathBadge\(href, title\) \{.*?\n  \})\n', "mkPathBadge"),
              extract(src, r'\n  (function markPathLinks\(root\) \{.*?\n  \})\n', "markPathLinks"),
              extract(src, r'\n  (let ISSUE_TPL = "";.*?\n  \})\n', "linkifyRefs")]
    if any(p is None for p in pieces) or urlpass is None:
        print("\nFAILED: " + ", ".join(_fails)); return 1

    if not (shutil.which("geckodriver") and shutil.which("firefox")):
        print("SKIP (behaviour): needs geckodriver + firefox")
        print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
        return 1 if _fails else 0
    uvicorn = next((c for c in (os.path.join(ROOT, ".venv/bin/uvicorn"),
                                os.path.expanduser("~/claude-code-web/.venv/bin/uvicorn"))
                    if os.path.exists(c)), shutil.which("uvicorn"))
    if not uvicorn:
        print("SKIP (behaviour): no uvicorn")
        print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
        return 1 if _fails else 0
    from test_ui_smoke import Driver

    import tempfile
    home = tempfile.mkdtemp(prefix="ccweb-msglinks-")
    os.makedirs(os.path.join(home, ".claude"))
    # The template as a host would set it — a FAKE repo. Where the real numbers live is
    # local knowledge and belongs in ~/.claude/cc_web.conf.
    TPL = "https://github.example/acme/widgets/pull/{#N}"
    open(os.path.join(home, ".claude", "cc_web.conf"), "w").write(
        f"token=t\nissue_link={TPL}\n")

    port, wd = free_port(), free_port()
    base = f"http://127.0.0.1:{port}"
    srv = subprocess.Popen([uvicorn, "cc_web:app", "--app-dir", ROOT, "--host", "127.0.0.1",
                            "--port", str(port), "--log-level", "warning"],
                           env=dict(os.environ, HOME=home, CC_WEB_TOKEN="t"),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    gecko = subprocess.Popen(["geckodriver", "--port", str(wd)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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

        print("=== the server hands the template to the page ===")
        req = urllib.request.Request(base + "/api/server-info", headers={"Authorization": "Bearer t"})
        info = json.load(urllib.request.urlopen(req, timeout=10))
        check("/api/server-info carries issue_link from the conf", info.get("issue_link") == TPL,
              str(info.get("issue_link")))

        drv = Driver(wd, width=1100, height=900)
        drv.go(base + "/view?path=/dev/null")      # any page on the origin: we need a DOM
        drv.wait("document.body ? 1 : 0", tries=60)
        # The shipped passes, plus the two things they read from the app around them.
        drv.js(r"""
          window.authToken = 't';
          window._sessionCwd = () => '/Users/me/work/proj';   // what a relative path hangs off
          window.fsFileUrl = (p) => location.origin + "/api/fs/file?path="
            + encodeURIComponent(p) + "&token=" + encodeURIComponent(authToken);
        """ + "\n".join(pieces) + """
          window.__t_urls = (tmp) => {
        """ + urlpass + """
          };
          window.__t_mark = markPathLinks;
          // Lifted functions are DECLARATIONS inside one execute/sync call, so they are
          // local to it — anything a later step needs has to be hung on window, which is
          // why every other helper here is too.
          window.fixRelBadges = fixRelBadges;
          window.__t_refs = linkifyRefs;
          window.__t_tpl = (v) => { ISSUE_TPL = v; };
          window.__t_render = (html) => {
            const d = document.createElement('div');
            d.innerHTML = html;
            __t_urls(d); __t_refs(d); __t_mark(d);
            return { text: d.textContent, html: d.innerHTML,
                     links: [...d.querySelectorAll('a:not(.path-sup):not(.ref-link)')].map(
                       a => a.getAttribute('href') + ' | ' + a.textContent),
                     sups: [...d.querySelectorAll('a.path-sup')].map(a => a.getAttribute('href')),
                     inPre: [...d.querySelectorAll('a.path-sup')].map(a => !!a.closest('pre')),
                     where: [...d.querySelectorAll('a.path-sup')].map(
                       a => (a.previousSibling ? a.previousSibling.nodeName : '-') + '/' + a.parentElement.tagName),
                     refs: [...d.querySelectorAll('a.ref-link')].map(
                       a => a.textContent + ' -> ' + a.getAttribute('href')) };
          };
          return 1;
        """)
        drv.js("__t_tpl(%s); return 1;" % json.dumps(TPL))

        def render(html):
            return drv.js("return __t_render(%s);" % json.dumps(html))

        print("=== ↗ after a file path ===")
        r = render("<p>see <code>/Users/me/.cache/report/v6.html</code> and /tmp/a/b.md</p>")
        check("every file path gets one arrow", len(r["sups"]) == 2, str(r["sups"]))
        check("...pointing at the file, with the token",
              all("/api/fs/file?path=" in h and "&token=t" in h for h in r["sups"]), str(r["sups"]))
        check("...percent-encoded, so a path with a space cannot cut the query short",
              "%2FUsers%2Fme%2F.cache%2Freport%2Fv6.html" in r["sups"][0], r["sups"][0])
        check("the path text itself is untouched — it is what people copy",
              "/Users/me/.cache/report/v6.html" in r["text"] and "/tmp/a/b.md" in r["text"],
              r["text"][:90])
        check("...and at the end of a `code` the arrow sits outside the grey box",
              r["where"][0] == "CODE/P", str(r["where"]))

        print("=== a path with no root, joined to the session's cwd ===")
        # "相对路径, 为什么不再弄角标" — because every form the matcher knew had an anchor.
        # A relative path means nothing by itself: handed to the server it resolves
        # against the SERVER process's cwd, wherever uvicorn was started. 相对路径 =
        # working dir + 相对路径, and the working dir is only known here.
        r = render("<p>图在 <code>dbg/aug2_sheet.png</code>。</p>")
        check("a bare relative path gets an arrow", len(r["sups"]) == 1, str(r["sups"]))
        check("...pointing at the session's cwd + the path",
              "path=%2FUsers%2Fme%2Fwork%2Fproj%2Fdbg%2Faug2_sheet.png" in (r["sups"] or [""])[0],
              str(r["sups"]))
        check("...and the text still reads as it was written",
              "dbg/aug2_sheet.png" in r["text"] and "/Users/me/work" not in r["text"], r["text"])
        r = render("<p>see <code>./out.md</code> then <code>../up/x.png</code></p>")
        check("./ and ../ are joined to it too (they were sent as-is before)",
              len(r["sups"]) == 2
              and "path=%2FUsers%2Fme%2Fwork%2Fproj%2Fout.md" in r["sups"][0]
              and "path=%2FUsers%2Fme%2Fwork%2Fproj%2F..%2Fup%2Fx.png" in r["sups"][1],
              str(r["sups"]))
        # Before any session is attached there is no cwd to join to, and an arrow whose
        # href is a guess at the server's own cwd is a 404 with a nice arrow on it.
        drv.js("window._sessionCwd = () => ''; return 1;")
        r = render("<p>图在 <code>dbg/aug2_sheet.png</code>。</p>")
        # Not "no arrow": that decision was permanent. A deep link (#s=…) renders the
        # transcript before the tab list answers, and nothing re-renders a message that
        # is already on screen — so a relative path in an older message never got its
        # arrow, which is what "相对路径的角标又没了" was. The arrow waits instead.
        check("no cwd yet → the arrow is there but has nowhere to go yet",
              r["sups"] == [None], str(r["sups"]))
        pend = drv.js("""
          const d = document.createElement('div');
          d.innerHTML = '<p>图在 <code>dbg/aug2_sheet.png</code>。</p>';
          document.body.appendChild(d);
          __t_urls(d); __t_refs(d); __t_mark(d);
          const a = d.querySelector('a.path-sup');
          const before = { pending: !!(a && a.dataset.rel), href: a ? a.getAttribute('href') : null };
          window._sessionCwd = () => '/Users/me/work/proj';
          fixRelBadges();
          const after = { pending: !!(a && a.dataset.rel), href: a ? a.getAttribute('href') : null };
          d.remove();
          return { before, after };
        """)
        check("...the arrow is there, marked pending, with no href to 404 on",
              pend["before"]["pending"] is True and not pend["before"]["href"], str(pend["before"]))
        check("...and the moment a cwd arrives it points at cwd + the path",
              pend["after"]["pending"] is False
              and "%2FUsers%2Fme%2Fwork%2Fproj%2Fdbg%2Faug2_sheet.png" in (pend["after"]["href"] or ""),
              str(pend["after"]))
        r = render("<p>see /tmp/a/b.md</p>")
        check("...while a rooted path never needed one", len(r["sups"]) == 1, str(r["sups"]))
        drv.js("window._sessionCwd = () => '/Users/me/work/proj'; return 1;")

        print("=== a URL that nothing else linkified ===")
        # In a `code` span the linkifier above does not touch it, so the text cannot be
        # clicked — that is the one place a URL needs the arrow. "https://... 这样的是不是
        # 也应该有 nage sup-script"
        r = render("<p>open <code>https://host.example:8443/api/fs/file?path=%2Fa%2Fb.html&amp;token=t</code> now</p>")
        check("a URL inside `code` gets an arrow straight to it",
              r["sups"] == ["https://host.example:8443/api/fs/file?path=%2Fa%2Fb.html&token=t"],
              str(r["sups"]))
        check("...placed outside the grey box, like a path",
              r["where"] == ["CODE/P"], str(r["where"]))
        r = render('<p>see <a href="https://x.example/a">https://x.example/a</a> please</p>')
        check("a URL that IS a link gets none (the text already goes there)",
              not r["sups"], str(r["sups"]))
        r = render("<p>at <code>https://host.example/d/e.html</code> ok</p>")
        check("...and the path inside a URL is not also read as a local file",
              len(r["sups"]) == 1 and r["sups"][0].startswith("https://host.example/d/e.html"),
              str(r["sups"]))
        r = render("<p>both <code>/tmp/a/b.md and https://x.example/y.html</code></p>")
        check("a path and a URL in one span get one arrow each, in order",
              len(r["sups"]) == 2 and "%2Ftmp%2Fa%2Fb.md" in r["sups"][0]
              and r["sups"][1] == "https://x.example/y.html", str(r["sups"]))

        print("=== a URL in a Chinese sentence ===")
        # Reported from a real message: the link read
        # "https://…/evm.html，页面返回" — the sentence after the URL was inside the <a>,
        # and clicking it went nowhere. Chinese writing puts NO space before 「，。、」,
        # so whitespace is not a word boundary here; the 🔗 popup already knew that and
        # the renderer did not, which is how one message showed two different URLs.
        r = render("<p>地址:https://host.example/evm.html,页面返回 200。</p>")
        check("the link stops at the comma, not at the next space",
              r["links"] == ["https://host.example/evm.html | https://host.example/evm.html"],
              str(r["links"]))
        check("...and the sentence after it is still text",
              ",页面返回 200。" in r["text"] and "页面返回" not in (r["links"][0] if r["links"] else ""),
              r["text"])
        r = render("<p>打开 https://host.example/a/b.html。然后呢</p>")
        check("a full stop 。 ends it too",
              r["links"] == ["https://host.example/a/b.html | https://host.example/a/b.html"],
              str(r["links"]))
        r = render("<p>see https://x.example/a. Next</p>")
        check("an English full stop is left out of the href, and kept in the text",
              r["links"] == ["https://x.example/a | https://x.example/a"] and ". Next" in r["text"],
              str(r["links"]) + r["text"])
        r = render("<p>见(https://x.example/y)吧</p>")
        check("...and a closing bracket is not part of the address",
              r["links"] == ["https://x.example/y | https://x.example/y"], str(r["links"]))
        # The arrow and the popup must agree with the link: three readings of "where does
        # this URL end" in one page is how they drifted apart in the first place.
        check("the 🔗 popup is built from the SAME pattern, not a second one",
              'const URLM = new RegExp(URL_RE_SRC, "g")' in src
              and len(re.findall(r"https\?:\\?/\\?/\[\^", src)) == 0,
              "no second URL regex in index.html")
        view = open(os.path.join(ROOT, "static", "view.html"), encoding="utf-8").read()
        blk = r'\n  (const URL_HOSTPATH = .*?const URL_RE_SRC = .*?;\n)'
        check("...and /view's copy is character-for-character the same",
              extract(src, blk, "index URL block") == extract(view, blk, "view URL block"))

        print("=== Chinese INSIDE a url, which is not the sentence ===")
        # Reported with a screenshot: http://host:8000/radknn?r=水&v=reg was linked only
        # as far as "?r=", and "水&v=reg" sat outside it as prose — a link that looks
        # whole and goes somewhere else. 汉字如果在=后面, 就是 url 的一部分.
        r = render("<p>页面:http://203.0.113.9:8000/radknn?r=水&amp;v=reg</p>")
        check("a CJK query VALUE belongs to the url",
              r["links"] == ["http://203.0.113.9:8000/radknn?r=水&v=reg | "
                             "http://203.0.113.9:8000/radknn?r=水&v=reg"], str(r["links"]))
        r = render("<p>开 http://h:8000/a?x=1&amp;y=汉字&amp;z=2 完</p>")
        check("...in any pair, not just the first", len(r["links"]) == 1
              and r["links"][0].startswith("http://h:8000/a?x=1&y=汉字&z=2 |"), str(r["links"]))
        # The sentence has to end somewhere, and CJK punctuation is where: a value is a
        # word, not a clause. This is the earlier bug's test, re-run through the query.
        r = render("<p>开 http://h/q?r=水。然后呢</p>")
        check("...but CJK punctuation still ends it",
              r["links"] == ["http://h/q?r=水 | http://h/q?r=水"], str(r["links"]))
        r = render("<p>开 http://h/q?r=水,然后呢</p>")
        check("...and so does a half-width comma before Chinese", len(r["links"]) == 1
              and "然后呢" not in r["links"][0], str(r["links"]))

        print("=== a fenced block that IS a list of paths ===")
        # "放到这个里面的, 就没法有角标了" — a fenced block was skipped wholesale, because a
        # diff or a script mentions twenty paths in passing. A block whose every line is a
        # path is the opposite: each line is a destination.
        r = render("<pre><code>/Users/me/shots/R1_docs_midturn.png\n"
                   "/Users/me/shots/A1_expired_card.png\n/Users/me/shots/A2_card.png\n</code></pre>")
        check("every line gets its arrow", len(r["sups"]) == 3, str(r["sups"]))
        check("...pointing at each file", all("%2FUsers%2Fme%2Fshots%2F" in h for h in r["sups"]),
              str(r["sups"]))
        check("...placed INSIDE the block, on the line it belongs to",
              r["inPre"] == [True, True, True], str(r["inPre"]))
        check("...and the lines themselves are untouched",
              r["text"].count("/Users/me/shots/") == 3, r["text"][:80])
        for html, why in [
                ("<pre><code>--- /tmp/one/two.py\n+++ /tmp/one/three.py\n</code></pre>", "a diff"),
                ("<pre><code>cp /tmp/a/b.md /tmp/c/d.md\nrm -rf /tmp/x\n</code></pre>", "a script"),
                ("<pre><code>2026-11-28 12:00 wrote /tmp/a/b.md\n</code></pre>", "a log line"),
                ("<pre><code># shots\n/tmp/a/b.png\n</code></pre>", "paths plus a comment"),
                ("<pre><code>/Users/me/shots/\n</code></pre>", "directories, with nothing to open")]:
            check(f"still no arrows: {why}", not render(html)["sups"], str(render(html)["sups"]))
        many = "".join(f"/tmp/a/f{i}.png\n" for i in range(41))
        check("...nor a 41-line manifest, which is a wall and not a list",
              not render(f"<pre><code>{many}</code></pre>")["sups"])

        print("=== where it stays out of the way ===")
        for html, why in [("<p>the dir /Users/me/.cache/report/ is where they land</p>",
                           "a directory has nothing to open"),
                          ("<pre><code>--- /tmp/one/two.py\n+++ /tmp/one/three.py\n</code></pre>",
                           "a fenced block would be all arrows"),
                          ('<p><a href="/x">/Users/me/report/v6.html</a></p>',
                           "it is already a link")]:
            r = render(html)
            check(f"no arrow: {why}", not r["sups"], str(r["sups"]))

        print("=== #1234 as a link ===")
        r = render("<p>fixed in #1234, see also #7 — not #12345678</p>")
        check("a bare reference becomes a link",
              r["refs"][:2] == ["#1234 -> https://github.example/acme/widgets/pull/1234",
                                "#7 -> https://github.example/acme/widgets/pull/7"], str(r["refs"]))
        check("...and an eight-digit number is not one", len(r["refs"]) == 2, str(r["refs"]))
        check("...while the text still reads as written",
              "#1234" in r["text"] and "#12345678" in r["text"], r["text"])
        for html, why in [("<p>colour #1a2b3c here</p>", "a hex colour (#1 followed by a letter)"),
                          ("<p>build #12ab of it</p>", "digits with a word after them"),
                          ("<p>version v1.2#3 of it</p>", "part of a token"),
                          ("<p>run <code>sed -n '#42p'</code></p>", "inside code"),
                          ('<p><a href="https://x/y#12">https://x/y#12</a></p>', "a URL fragment")]:
            r = render(html)
            check(f"not linked: {why}", not r["refs"], str(r["refs"]))

        print("=== unset means nothing happens ===")
        drv.js("__t_tpl(''); return 1;")
        r = render("<p>fixed in #1234, file /tmp/a/b.md</p>")
        check("no template → #1234 stays plain text", not r["refs"] and "#1234" in r["text"],
              str(r["refs"]))
        check("...but the path arrow does not depend on it", len(r["sups"]) == 1, str(r["sups"]))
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
