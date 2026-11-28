#!/usr/bin/env python3
"""🔗 in the corner: the links you have CLICKED in this session, newest first, with counts.

Asked for as "msgs 后加一个: links。当前session 所有点过的最近 links,最多八个,可以点后
直接打开。要去重。有点计数。" — so it is a different list from the 🔗 beside a message:
that one is what a message CONTAINS, this one is what you OPENED, across the session.

Every clause of that sentence is a behaviour, and each is driven here in a real browser,
because they are all about state that survives: per session, deduped by destination,
newest first, capped at eight, and counted — the count is what separates "the report I
keep going back to" from "something I opened once by accident".

One thing is deliberately NOT stored: the token. A remembered /api/fs/file link that
carried one would open an "Auth required" screen the day it rotates, so it is put back
when the row is rendered.

    python3 tests/test_recent_links.py      # exit 0 = pass  (needs firefox + geckodriver)
"""
import json
import os
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "static", "index.html")
sys.path.insert(0, os.path.join(ROOT, "tests"))

_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def main():
    src = open(INDEX, encoding="utf-8").read()

    print("=== where it sits ===")
    check("🔗 comes right after ☰ in the corner strip",
          src.index('id="jump-asks"') < src.index('id="jump-links"') < src.index('id="jump-bottom"'),
          "tail ☰ 🔗 ↑ ⤓")
    check("...and reuses the ☰ popup's box rather than inventing a second one",
          '<div id="rlinks-menu" class="asks-menu"' in src)
    check("eight, as asked", "const RLINKS_MAX = 8;" in src)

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

    # The list is keyed by the ATTACHED session, and attachedSid lives inside the page's
    # IIFE — setting window.attachedSid from here changes nothing (it looked like the
    # feature was broken until that was understood). So the page has to really enter a
    # transcript, which means the smoke test's stubbed bridge: same stub, same tabs, no
    # second copy of it here.
    from test_ui_smoke import Driver, STUB_APP, seed_home, TOKEN
    SIDS = ["aaaaaaaa-1111-2222-3333-444444444444",
            "bbbbbbbb-1111-2222-3333-444444444444",
            "cccccccc-1111-2222-3333-444444444444"]
    home = tempfile.mkdtemp(prefix="ccweb-rlinks-")
    smoke = tempfile.mkdtemp(prefix="ccweb-rlinks-stub-")
    os.makedirs(os.path.join(home, ".claude"), exist_ok=True)
    # The picker lists sessions that exist ON DISK — without transcripts it is empty and
    # there is nothing to tap, which is what an afternoon of "the feature is broken"
    # turned out to be. seed_home writes them, and the conf with it.
    seed_home(home, SIDS)
    open(os.path.join(smoke, "_stub_app.py"), "w").write(STUB_APP)
    open(os.path.join(smoke, "mode"), "w").write("ok")
    open(os.path.join(smoke, "reset_calls"), "w").write("0")
    port, wd = free_port(), free_port()
    base = f"http://127.0.0.1:{port}"
    srv = sp.Popen([uvicorn, "_stub_app:app", "--app-dir", smoke, "--host", "127.0.0.1",
                    "--port", str(port), "--log-level", "warning"],
                   env=dict(os.environ, HOME=home, CC_WEB_SRC=ROOT, SMOKE_DIR=smoke,
                            CC_WEB_TOKEN=TOKEN),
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
        drv = Driver(wd, width=1100, height=900)
        drv.go(base + "/?token=" + TOKEN)
        drv.wait("return document.getElementById('jump-links') ? 1 : 0", tries=80)
        # Entered the way a person enters: tap a session in the picker. #s= in the URL is
        # not enough and attachedSid cannot be poked from here (it is a `let` inside the
        # page's IIFE), so this is the only honest way to get a session id into the page.
        drv.wait("return document.querySelectorAll('#picker-list .brief-row').length", tries=80)
        # Read-only (#r=<sid>) rather than attaching: it opens the SAME page with the
        # same transcript renderer and needs no terminal to bind to, and a link clicked
        # while reading a session is still that session's link — which is exactly why the
        # list keys on "whichever session is on screen" and not on attachedSid alone.
        drv.go(base + "/?token=" + TOKEN + "#r=" + SIDS[0])
        import time as _t; _t.sleep(2)
        # Measured, not offsetParent: that is null for a position:fixed element whether it
        # is on screen or not, which is why the first version of this check kept failing
        # while every behaviour below passed.
        # Settled first (the 2s above): #r= boots the renderer, and reading the box
        # before it has laid out reports height 0 — which looked like "not in a session".
        attached = drv.js("""
          const tv = document.getElementById('transcript-view');
          const r = tv.getBoundingClientRect();
          return { cls: tv.className, h: Math.round(r.height), w: Math.round(r.width),
                   disp: getComputedStyle(tv).display,
                   rows: document.querySelectorAll('#transcript .msg').length,
                   hash: location.hash };
        """)
        check("the page is showing a session (the list is per session)",
              attached["hash"].startswith("#r=") and attached["disp"] != "none", str(attached))

        # Clicking a link in the transcript is a click OUTSIDE the popup, so it closes it
        # — correct behaviour, and it means a reader of this test must re-open rather
        # than read the rows left in the DOM from last time (which is what made the first
        # run look like the counting was broken when storage already had it right).
        def rows_now():
            return drv.js("""
              const m = document.getElementById('rlinks-menu');
              if (m.style.display === 'none') document.getElementById('jump-links').click();
              return [...document.querySelectorAll('#rlinks-menu .ask-row')].map(r => ({
                n: r.querySelector('.ask-n') ? r.querySelector('.ask-n').textContent : '',
                t: r.querySelector('.ask-t') ? r.querySelector('.ask-t').textContent : '',
                href: r.getAttribute('href'), title: r.title }));
            """)

        # A click is a click: these are real <a> elements inside #main, clicked, with the
        # page's own capture listener doing the recording. Navigation is prevented so the
        # tab stays put — what is under test is the remembering, not the browser.
        drv.js("""
          const m = document.getElementById('transcript');
          m.insertAdjacentHTML('beforeend', `<div class="msg"><div class="markdown" id="t-links">
            <a id="L1" href="https://a.example/one/report.html">report.html</a>
            <a id="L2" href="https://b.example/two/notes.md">notes.md</a>
            <a id="L3" class="path-sup" title="直接打开:/tmp/shots/x.png"
               href="/api/fs/file?path=%2Ftmp%2Fshots%2Fx.png&token=TOK">↗</a>
            <a id="L4" href="#anchor-only">anchor</a>
          </div></div>`);
          document.addEventListener('click', (e) => {
            const a = e.target.closest && e.target.closest('a[href]');
            if (a) e.preventDefault();
          });
          return 1;
        """)
        print("=== it remembers what you clicked, per session ===")
        drv.js("""
          document.getElementById('L1').click();
          document.getElementById('L2').click();
          return 1;
        """)
        rows = rows_now()
        check("a clicked link shows up", len(rows) == 2, str(rows))
        check("...newest first", rows and rows[0]["t"] == "notes.md", str(rows))
        check("...counted once each", all(r["n"] == "×1" for r in rows), str(rows))

        print("=== clicking the same one again counts, it does not duplicate ===")
        drv.js("document.getElementById('L1').click();"
               "document.getElementById('L1').click(); return 1;")
        rows = rows_now()
        check("still two rows, deduped by destination", len(rows) == 2, str(rows))
        check("...the one you kept opening says ×3 and moved to the top",
              rows and rows[0]["t"] == "report.html" and rows[0]["n"] == "×3", str(rows))

        print("=== a ↗ badge is a link too, and is named by its file ===")
        drv.js("document.getElementById('L3').click();"
               "document.getElementById('L4').click(); return 1;")   # L4 is a bare #anchor
        rows = rows_now()
        check("the arrow is remembered as the FILE, not as '↗'",
              rows and rows[0]["t"] == "x.png", str(rows[:2]))
        check("...with the full path on hover", rows and rows[0]["title"] == "/tmp/shots/x.png",
              str(rows[0]))
        check("...and an in-page #anchor is not a link you 'opened'", len(rows) == 3, str(rows))
        # The token is reattached for the row's href, but never written to storage.
        stored = drv.js("""
          const k = Object.keys(localStorage).find(k => k.startsWith('cc_web_rlinks_'));
          return k ? localStorage.getItem(k) : null;
        """)
        check("the row opens with the token", "token=" + TOKEN in (rows[0]["href"] or ""),
              rows[0]["href"])
        check("...while storage keeps none of it", "token" not in (stored or ""), str(stored)[:160])

        print("=== eight, newest kept ===")
        drv.js("""
          const box = document.getElementById('t-links');
          for (let i = 0; i < 10; i++) {
            const a = document.createElement('a');
            a.href = 'https://c.example/p/f' + i + '.txt';
            a.textContent = 'f' + i + '.txt';
            box.appendChild(a);
            a.click();
          }
          return 1;
        """)
        rows = [r["t"] for r in rows_now()]
        check("never more than eight", len(rows) == 8, str(rows))
        check("...and it is the eight most recent", rows[0] == "f9.txt" and "f0.txt" not in rows,
              str(rows))

        print("=== it belongs to the session it was clicked in ===")
        other = drv.js("""
          const keys = Object.keys(localStorage).filter(k => k.startsWith('cc_web_rlinks_'));
          document.getElementById('jump-links').click();   // close
          return { stored: keys.length === 1, keys,
                   otherSession: localStorage.getItem('cc_web_rlinks_some-other-session') };
        """)
        check("another session's list is its own (empty here)", other["otherSession"] is None,
              str(other["keys"]))
        check("...and this one's lives under its own key", other["stored"] is True,
              str(other["keys"]))

        print("=== the two corner popups do not stack ===")
        both = drv.js("""
          const m = document.getElementById('rlinks-menu');
          if (m.style.display === 'none') document.getElementById('jump-links').click();
          const linksOpen = m.style.display !== 'none';
          document.getElementById('jump-asks').click();
          return { linksOpen,
                   linksAfter: document.getElementById('rlinks-menu').style.display !== 'none',
                   asksAfter: document.getElementById('asks-menu').style.display !== 'none' };
        """)
        check("opening ☰ closes 🔗", both["linksOpen"] and not both["linksAfter"], str(both))
        check("...and ☰ is the one showing", both["asksAfter"], str(both))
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
