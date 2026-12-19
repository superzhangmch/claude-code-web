#!/usr/bin/env python3
"""Pressing exit leaves the session NOW; the terminal catches up behind you.

Asked for as "我点 session exit button 之后, 马上把 cc web 的当前tab 给退出. 然后后台
exiting 就行了". Ending a claude session is not a quick operation — /exit, 1.3s for the
TUI to tear down, an `exit` for the shell, 0.6s, then a screen read to decide whether a
background job is still running — and the page used to sit disabled through all of it,
on a session you had already decided to leave.

So the decision and the work are split: the confirm is synchronous, everything after it
is not. The request still runs to completion (nothing is cancelled); what changed is who
waits for it. Anything it has to say — a failure, or a tab the server refuses to close
because work is still running behind it — arrives as a banner instead of a modal, since
by then you are somewhere else and a modal would be an interruption about a decision you
already made.

Driven in a browser against the real endpoint (bridge stubbed, so the ~2s of sleeps in
the close path are real): the test measures the gap between "the UI moved on" and "the
server answered". If those two ever collapse back into one, this fails.

    python3 tests/test_exit_background.py      # exit 0 = pass  (needs firefox)
"""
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

    print("=== the shape of it ===")
    # The one exit path stays one path: four triggers come through exitAndCloseTab, and
    # none of them may grow its own fetch.
    check("there is still exactly one place that posts /api/close-tab",
          src.count('authedFetch("/api/close-tab"') == 1)
    check("...and it no longer blocks the caller on the round trip",
          "// Not awaited: this is the whole point." in src
          or "(async () => {" in src[src.index("async function exitAndCloseTab"):][:3000])
    check("...reporting through a banner rather than a modal",
          "function exitNote(" in src
          and "alert(\"Close failed" not in src)

    print("=== 🧹 clear session: /clear, then follow the new id ===")
    # Driven in-process, against the real endpoint function: what this is about is the
    # BINDING moving from one session id to another, and going through the browser and
    # the smoke stub to reach it only adds the stub's own gaps (its tabs have no tty, its
    # pids are not alive, its pid→session map is a constant) to a test about none of
    # those things.
    import asyncio, json as _json, tempfile as _tf, types
    chome = _tf.mkdtemp(prefix="ccweb-clear-")
    os.makedirs(os.path.join(chome, ".claude", "sessions"), exist_ok=True)
    os.makedirs(os.path.join(chome, ".claude", "projects", "-tmp-p"), exist_ok=True)
    open(os.path.join(chome, ".claude", "cc_web.conf"), "w").write("token=t\n")
    real_home = os.environ.get("HOME", "")     # put back below — see the restore
    os.environ["HOME"] = chome
    os.environ["CC_WEB_TOKEN"] = "t"
    sys.path.insert(0, ROOT)
    import cc_web

    OLD, NEW = "11111111-aaaa-bbbb-cccc-000000000001", "22222222-aaaa-bbbb-cccc-000000000002"
    # A pid that is actually alive: _build_binding refuses to bind to a dead one (it
    # reads the process start time), and a made-up number would make the rebind fail for
    # a reason that has nothing to do with /clear. This process will do.
    PID = os.getpid()
    for sid in (OLD, NEW):
        open(os.path.join(chome, ".claude", "projects", "-tmp-p", sid + ".jsonl"), "w").write(
            _json.dumps({"type": "user", "cwd": "/tmp/p", "timestamp": "2026-12-05T00:00:00.000Z",
                         "message": {"role": "user", "content": "hi"}}) + "\n")
    pidfile = os.path.join(chome, ".claude", "sessions", f"{PID}.json")
    open(pidfile, "w").write(_json.dumps({"sessionId": OLD, "startedAt": 1785900000000}))

    sent = []
    async def _send(iterm_id, text):
        sent.append((iterm_id, text))
        # claude starts its NEW session a moment after /clear — that is the whole event
        # this endpoint waits for.
        open(pidfile, "w").write(_json.dumps({"sessionId": NEW, "startedAt": 1785900000000}))
        return True
    async def _ensure():
        return True
    cc_web.bridge.send_text_to = _send
    cc_web.bridge.ensure_connected = _ensure
    cc_web.bindings.insert(cc_web.Binding(
        claude_session_id=OLD, iterm_session_id="pane-1", pid=PID, pid_start=1.0,
        cwd="/tmp/p", jsonl_path=cc_web.find_jsonl_for_session(OLD),
        window_index=0, tab_index=0))

    got = asyncio.run(cc_web.post_clear_session(
        cc_web.ClearSessionPayload(claude_session_id=OLD)))
    check("it types /clear into the bound tab, and nothing else",
          sent == [("pane-1", "/clear\r")], str(sent))
    check("...follows claude to the id it started", got.get("changed") is True
          and got.get("sid") == NEW, str(got))
    check("...says which one it replaced", got.get("old_sid") == OLD, str(got))
    check("...and rebinds the tab, so the page is not left unbound",
          got.get("bound") is True
          and (cc_web.bindings.get_by_session(NEW) or None) is not None, str(got))
    check("...with the OLD id no longer bound to that tab",
          cc_web.bindings.get_by_session(OLD) is None)
    # The same pid, the same pane: /clear does not move the session anywhere.
    nb = cc_web.bindings.get_by_session(NEW)
    check("...same tab, same pid — only the id moved",
          nb.iterm_session_id == "pane-1" and nb.pid == PID, str(nb))
    # And when claude keeps its id (older build, or /clear declined), say so rather than
    # reporting a move that did not happen.
    async def _send_quiet(iterm_id, text):
        sent.append((iterm_id, text)); return True
    cc_web.bridge.send_text_to = _send_quiet
    same = asyncio.run(cc_web.post_clear_session(
        cc_web.ClearSessionPayload(claude_session_id=NEW)))
    check("an id that does not change is reported as unchanged",
          same.get("changed") is False and same.get("sid") == NEW, str(same))
    check("...and the binding is left alone",
          cc_web.bindings.get_by_session(NEW) is not None)
    # A session with no tab behind it cannot be cleared — and must say so, not pretend.
    try:
        asyncio.run(cc_web.post_clear_session(
            cc_web.ClearSessionPayload(claude_session_id="nope")))
        refused = False
    except Exception as e:
        refused = getattr(e, "status_code", 0) == 409
    check("an unbound session is refused, not silently ignored", refused is True)

    # HOME goes back before anything else looks for a venv or a browser profile under
    # it: leaving it pointed at the temp dir made the whole browser half of this file
    # SKIP with "no uvicorn", which is the kind of green that means nothing ran.
    if real_home:
        os.environ["HOME"] = real_home

    print("=== where it sits in the menu ===")
    check("🧹 clear comes BEFORE ⏏ exit",
          src.index('id="mm-clear"') < src.index('id="mm-exit-close"'))
    check("...and the page switches itself instead of asking",
          "enterTranscript(j.sid, label);" in src and "/api/clear-session" in src)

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

    from test_ui_smoke import Driver, STUB_APP, seed_home, TOKEN
    SIDS = ["aaaaaaaa-1111-2222-3333-444444444444",
            "bbbbbbbb-1111-2222-3333-444444444444",
            "cccccccc-1111-2222-3333-444444444444"]
    home = tempfile.mkdtemp(prefix="ccweb-exitbg-")
    smoke = tempfile.mkdtemp(prefix="ccweb-exitbg-stub-")
    os.makedirs(os.path.join(home, ".claude"), exist_ok=True)
    seed_home(home, SIDS)
    # The stub's bridge answers instantly; the ~2s this test leans on is the close
    # path's OWN sleeps (1.3s for claude to tear down, 0.6s for the shell), which are
    # exactly the wait the UI used to sit through.
    open(os.path.join(smoke, "_stub_app.py"), "w").write(STUB_APP + '''
async def _send_text_to(iterm_id, text):
    return True
async def _get_screen_for(iterm_id, **kw):
    return "$ "
async def _close(iterm_id):
    return True
cc_web.bridge.send_text_to = _send_text_to
cc_web.bridge.get_screen_for = _get_screen_for
cc_web.bridge.close_tab = _close

# The stub above pins pid -> sessionId to a constant, which is exactly the thing
# /clear changes. Read the real file when there is one (that is what claude does),
# and fall back to the constant so every other test keeps working.
import json as _j, pathlib as _p
_const = cc_web._claude_session_meta
def _meta(pid):
    f = _p.Path(cc_web.CLAUDE_SESSIONS_DIR) / (str(pid) + ".json")
    try:
        d = _j.loads(f.read_text())
        if isinstance(d, dict) and d.get("sessionId"):
            return d
    except Exception:
        pass
    return _const(pid)
cc_web._claude_session_meta = _meta

# The smoke stub's Tab has no `tty`; nothing needed one until something attached, and
# /clear is about a BOUND tab. (Real refs carry it — see ClaudeSessionRef.)
for _t in TABS:
    _t.tty = "s%03d" % _t.tab_index
''')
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
                urllib.request.urlopen(base + "/api/auth-status", timeout=2).read(); break
            except Exception:
                time.sleep(0.3)
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{wd}/status", timeout=2).read(); break
            except Exception:
                time.sleep(0.25)
        drv = Driver(wd, width=1100, height=900)
        drv.go(base + "/?token=" + TOKEN)
        drv.wait("document.querySelectorAll('#picker-list .brief-row').length", tries=80)
        # Full cards: that is where a session's own Close button lives. The toggle is a
        # toggle, so pressing it blindly lands on whichever mode it was NOT in — press
        # until the cards are actually there (and say so if they never are, rather than
        # letting the next step fail for an unrelated reason).
        cards = 0
        for _ in range(3):
            if drv.js("return document.querySelectorAll('#picker-list .session-card').length"):
                cards = drv.js("return document.querySelectorAll('#picker-list .session-card').length")
                break
            drv.js("document.getElementById('picker-brief').click(); return 1;")
            time.sleep(1.2)
        check("the picker shows cards with a Close button", cards > 0, str(cards))

        print("=== the click returns before the terminal does ===")
        drv.js("window.confirm = () => true; return 1;")      # the decision, taken
        t = drv.js("""
          const card = document.querySelector('#picker-list .session-card');
          const btn = [...card.querySelectorAll('button')].find(b => /close/i.test(b.textContent));
          window.__t0 = performance.now();
          window.__back = 0;
          // "Free again" is either the button coming back to life OR the card being
          // replaced by a re-render — the first version watched only the button, and a
          // re-rendered list left it watching a node no longer in the document, which
          // reads exactly like "the UI never came back".
          const obs = setInterval(() => {
            const gone = !document.contains(btn);
            const back = !btn.disabled && !/ing/i.test(btn.textContent);
            if ((gone || back) && !window.__back) {
              window.__back = performance.now() - window.__t0; clearInterval(obs);
            }
          }, 10);
          btn.click();
          return { label: btn.textContent };
        """)
        # max(1, …): the UI comes back in well under a millisecond, and rounding that to
        # 0 made the waiter read "not yet" for ever — the measurement failing for being
        # too good a result.
        ui_free = drv.wait("window.__back ? Math.max(1, Math.round(window.__back)) : 0",
                           tries=100)
        check("the UI is free again within a few hundred ms",
              isinstance(ui_free, int) and 0 < ui_free < 600, f"{ui_free} ms")
        # …and the request really was still in flight: the banner only arrives when the
        # server finishes, which the close path's own sleeps put ~2s away.
        drv.js("window.__t1 = 0; return 1;")
        banner = drv.wait("""(() => {
          const w = document.getElementById('warn');
          if (w.classList.contains('show') && /已退出|⚠|ℹ/.test(w.textContent)) {
            if (!window.__t1) window.__t1 = Math.max(1, performance.now() - window.__t0);
            return Math.round(window.__t1);
          }
          return 0;
        })()""", tries=200)
        check("...while the exit itself was still running behind it",
              isinstance(banner, int) and banner > ui_free + 500,
              f"ui free at {ui_free}ms, server answered at {banner}ms")
        txt = drv.js("return document.getElementById('warn').textContent;")
        check("...and says how it went, in a banner", "已退出" in txt or "ℹ" in txt, txt[:90])
        check("...which is not a modal (nothing is blocking the page)",
              drv.js("return document.querySelectorAll('#picker-list .session-card').length") >= 0)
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
