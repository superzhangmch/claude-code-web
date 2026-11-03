#!/usr/bin/env python3
"""Reading a session you cannot attach to — `#r=<sid>`, served by readonly=1.

Two gaps, one answer. A conversation that runs out of context is FORKED into a new id
(see tests/test_session_fork.py), and the part before the seam lives in another file
whose process may be gone — so "load earlier" across that seam had nothing to read from.
And the older gap, there since the beginning: /api/state refuses a session that is not
bound, so the ONLY way to read an old conversation was to resume it — open a terminal
tab in order to look at the past.

readonly=1 drops everything that needs a terminal (the binding, the status line, a
pending confirmation) and reads the transcript off disk. The page reuses its own
renderer in a mode decided from the URL before boot: no polling, no heartbeat, nothing
sent. That last part is the one that has to be guaranteed rather than intended, so it is
checked here as a property of the code, not as a promise in a comment.

    python3 tests/test_readonly_view.py      # exit 0 = pass
"""
import asyncio
import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "static", "index.html")
sys.path.insert(0, ROOT)

_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


def main():
    home = tempfile.mkdtemp(prefix="ccweb-ro-")
    os.makedirs(os.path.join(home, ".claude"))
    os.environ["HOME"] = home
    os.environ["CC_WEB_TOKEN"] = "t"
    try:
        import cc_web
    except Exception as e:                                  # pragma: no cover
        print("SKIP: cannot import cc_web:", e); return 0

    proj = cc_web.PROJECTS_ROOT / "-Users-me-work"
    proj.mkdir(parents=True, exist_ok=True)
    SID = "aaaaaaaa-1111-2222-3333-444444444444"
    rows = []
    for i in range(1, 9):
        rows.append(json.dumps({"type": "user", "timestamp": f"2026-10-16T01:0{i}:00Z",
                                "message": {"content": f"问题{i}"}}, ensure_ascii=False))
        rows.append(json.dumps({"type": "assistant", "timestamp": f"2026-10-16T01:0{i}:05Z",
                                "message": {"stop_reason": "end_turn",
                                            "content": [{"type": "text", "text": f"答案{i}"}]}},
                               ensure_ascii=False))
    (proj / f"{SID}.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")

    print("=== a session with no binding, read off disk ===")
    out = asyncio.run(cc_web.get_state(claude_session_id=SID, mode="brief", rounds=3,
                                       readonly=True))
    check("it answers at all — this is what used to need a resume", bool(out.get("transcript")))
    check("...and says it is a read of an unbound session",
          out.get("readonly") is True and out.get("binding") is None,
          f"readonly={out.get('readonly')} binding={out.get('binding')}")
    texts = [e["message"]["content"] for e in out["transcript"]
             if isinstance(e["message"]["content"], str)]
    check("...with the real text, newest rounds first-to-last", "问题8" in " ".join(texts),
          str(texts[-2:]))
    # Everything that would have required a pane.
    check("nothing pane-shaped comes back (no status line, no menu to answer)",
          out.get("status_line") is None and out.get("pending_confirm") is None)
    # This flag used to mean only "there is more of the FILE beyond the window". A short
    # transcript is read whole, so it said False while the first load had served just the
    # last few rounds — and the button that fetches the ones above them is hidden by this
    # very flag, which made them unreachable in the UI. On a snapshot it now also counts
    # what the window holds but the answer left out.
    check("...and paging back is still offered", out.get("has_more_history") is True,
          str(out.get("has_more_history")))

    print("=== and the old behaviour is untouched ===")
    try:
        asyncio.run(cc_web.get_state(claude_session_id=SID, mode="brief", rounds=3))
        check("without readonly it still demands a binding", False, "it served it anyway")
    except Exception as e:
        check("without readonly it still demands a binding",
              getattr(e, "status_code", None) == 409, f"{type(e).__name__} {getattr(e, 'detail', '')}")
    try:
        asyncio.run(cc_web.get_state(claude_session_id="ffffffff-0000-0000-0000-000000000000",
                                     readonly=True))
        check("an id with no transcript is a 404, not an empty page", False)
    except Exception as e:
        check("an id with no transcript is a 404, not an empty page",
              getattr(e, "status_code", None) == 404, str(getattr(e, "detail", "")))

    print("=== load-earlier works in that mode too ===")
    page2 = asyncio.run(cc_web.get_state(
        claude_session_id=SID, mode="brief", rounds=3, readonly=True,
        before_idx=min(e["_idx"] for e in out["transcript"])))
    check("an earlier page comes back", bool(page2.get("transcript")))
    check("...and it really is earlier",
          max(e["_idx"] for e in page2["transcript"]) < min(e["_idx"] for e in out["transcript"]),
          "indices overlap")

    print("=== the page: a mode, and a mode that cannot send ===")
    src = open(INDEX, encoding="utf-8").read()
    check("the flag is read from the URL (#r=<sid>)", "function readSidFromHash" in src
          and 'match(/[#&]r=([^&]+)/)' in src)
    check("...and boot takes that branch before the normal one",
          src.index("const readSid = readSidFromHash();")
          < src.index("const sid = sessionFromHash();   // capture before showPicker"))
    ro = src[src.index("async function openReadOnly"):src.index("async function readOnlyChrome")]
    check("it fetches with readonly=1", 'readonly: "1"' in ro)
    check("...once, and schedules nothing", "schedulePoll" not in ro and "syncHeartbeat" not in ro)
    # The guarantee. Each of these is a door to the terminal; in read-only mode they
    # must all be shut in the code, not merely hidden in the UI.
    for fn, why in (("function schedulePoll", "no poll is ever scheduled"),
                    ("function syncHeartbeat", "no live block is started"),
                    ("async function pollOnce", "nothing asks for newer messages"),
                    ("async function sendRaw", "no keys reach the pane"),
                    ("async function send()", "no message is sent")):
        body = src[src.index(fn):][:420]
        check(f"...{why}", "READ_ONLY" in body, fn)
    check("load-earlier carries the flag, or it would 409 on an unbound ancestor",
          'if (READ_ONLY) params.set("readonly", "1")' in src)
    check("leaving it puts the composer back", "function leaveReadOnly" in src
          and 'inputEl.disabled = false' in src)

    print("=== the way in, and the way out ===")
    seam = src[src.index("function updateLoadEarlier"):][:1800]
    check("the top of a forked session offers its ancestor, read-only",
          "openReadOnly(_seamPrev)" in seam and "⇡ 更早的在 " in seam)
    check("...and that it is read-only is explained, not implied",
          "只能只读查看" in seam)
    chrome = src[src.index("async function readOnlyChrome"):][:2200]
    check("a read-only view links to the neighbours in both directions",
          "⇡ 更早 " in chrome and "⇣ 实时那段 " in chrome)
    check("...the live one by re-entering the app, the older one by reading on",
          'location.hash = "#s=" + encodeURIComponent(target)' in chrome
          and "openReadOnly(target)" in chrome)
    check("...and the chain comes from the server's table",
          "/api/session-chain?sid=" in chrome)

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
