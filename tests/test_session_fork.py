#!/usr/bin/env python3
"""When the context runs out, claude FORKS the session — follow it.

Measured on mac-pro (2026-10-16), from "为啥忽然丢消息了 / 其实已经 idle 了,但一直不显示":
a 240MB transcript ended with

    {"type":"continued-in","sessionId":"b001fb14…","continuedInSessionId":"50103d25…"}

and everything after that went to 50103d25.jsonl, whose first real message is a
`isCompactSummary: true` user entry — "continued from a previous conversation that ran
out of context". Not a rename: a new process came up 8s later with
`--session-id 50103d25… --fork-session --resume …`, and ~/.claude/sessions kept BOTH
pid→sid records. The browser sat on a file that had stopped growing, with a tool_use
whose result had landed in the next file — which is also why it read as permanently
busy, and why /api/tabs still showed the OLD id (pane→sid resolution matched the parent
process first).

What this pins:

  * the link is found by reading the END of a transcript (one tail read, mtime-gated),
    and a half-written last line must not hide it;
  * the table is ON DISK, both directions, so a fork that happened while cc-web was down
    is still walkable — the child's own file says nothing about its parent;
  * following goes to the LAST id in the chain, not the next one. A page left open can
    sit through several forks, and every intermediate file is just as dead;
  * the browser re-attaches instead of reloading, and NOTHING touches the terminal: the
    old process is still alive, so "close the old one" is a detach, never /exit and
    never a new tab.

    python3 tests/test_session_fork.py      # exit 0 = pass
"""
import json
import os
import re
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "static", "index.html")
sys.path.insert(0, ROOT)

_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


A = "b001fb14-b652-492b-b461-93696e5d803c"
B = "50103d25-6659-4ff6-9702-4a3dbd684237"
C = "7c0ffee0-0000-4000-8000-000000000003"


def main():
    home = tempfile.mkdtemp(prefix="ccweb-fork-")
    os.makedirs(os.path.join(home, ".claude"))
    os.environ["HOME"] = home
    os.environ["CC_WEB_TOKEN"] = "t"
    try:
        import cc_web
    except Exception as e:                                  # pragma: no cover
        print("SKIP: cannot import cc_web:", e); return 0

    proj = cc_web.PROJECTS_ROOT / "-Users-me-work"
    proj.mkdir(parents=True, exist_ok=True)

    def turn(text):
        return json.dumps({"type": "assistant", "timestamp": "2026-10-16T02:55:58Z",
                           "message": {"stop_reason": "end_turn",
                                       "content": [{"type": "text", "text": text}]}},
                          ensure_ascii=False)

    def write(sid, lines):
        (proj / f"{sid}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    cont = lambda src, dst: json.dumps({"type": "continued-in", "sessionId": src,
                                        "continuedInSessionId": dst})
    # A was forked into B; B is the live one.
    write(A, [turn("旧的那份"), json.dumps({"type": "cost-state"}), cont(A, B)])
    write(B, [json.dumps({"type": "ai-title", "aiTitle": "x", "sessionId": B}),
              json.dumps({"type": "user", "isCompactSummary": True,
                          "message": {"content": "This session is being continued from a "
                                                 "previous conversation that ran out of context."}}),
              turn("新的那份")])

    print("=== reading the end of a transcript ===")
    nxt = cc_web._jsonl_tail_link(proj / f"{A}.jsonl")
    check("the fork record at the end of the parent is found", nxt == B, nxt)
    check("...and a file that was not forked says nothing",
          cc_web._jsonl_tail_link(proj / f"{B}.jsonl") == "")
    # claude appends while we read. A truncated final line must not hide the record on
    # the line above it.
    (proj / f"{A}.jsonl").write_text(
        "\n".join([turn("旧的那份"), cont(A, B), '{"type":"assistant","mess']),
        encoding="utf-8")
    check("a half-written last line does not hide it",
          cc_web._jsonl_tail_link(proj / f"{A}.jsonl") == B)
    write(A, [turn("旧的那份"), json.dumps({"type": "cost-state"}), cont(A, B)])
    check("a file that does not exist is not an error",
          cc_web._jsonl_tail_link(proj / "nope.jsonl") == "")

    print("=== the table, on disk and both ways ===")
    found = cc_web._chain_scan(force=True)
    check("a scan of the project dir finds the link", found >= 1, str(found))
    check("...forward", (cc_web._chain.get(A) or {}).get("next") == B, str(cc_web._chain.get(A)))
    check("...and backward, which is the direction no single file knows",
          (cc_web._chain.get(B) or {}).get("prev") == A, str(cc_web._chain.get(B)))
    check("...with where each one lives, so walking back does not re-scan every project",
          str((cc_web._chain.get(B) or {}).get("path") or "").endswith(f"{B}.jsonl"))
    check("it is written to disk, not held in memory",
          cc_web._CHAIN_PATH.exists() and A in cc_web._CHAIN_PATH.read_text(encoding="utf-8"),
          str(cc_web._CHAIN_PATH))
    # A restart must not lose it: that is the whole point of persisting (a fork can
    # happen while cc-web is down, and only the parent's file records it).
    cc_web._chain = {}; cc_web._chain_scanned = {}
    cc_web._chain_load()
    check("...and survives a restart", (cc_web._chain.get(B) or {}).get("prev") == A)

    print("=== following goes to the LAST id, not the next one ===")
    # B ran out of context too, while the page was still sitting on A.
    write(B, [turn("中间那份"), cont(B, C)])
    write(C, [turn("真正活着的那份")])
    # A fresh process: nothing read yet, nothing recently checked. (Both gates have to
    # be cleared — the rate limit below is deliberately sticky.)
    cc_web._chain_scanned = {}; cc_web._chain_checked_at = {}
    check("A → C, through B", cc_web._chain_live_tail(A) == C, cc_web._chain_live_tail(A))
    check("...and the live one resolves to itself", cc_web._chain_live_tail(C) == C)
    check("a chain that loops back on itself still terminates",
          cc_web._chain_live_tail(B) == C)

    print("=== the cost of asking, on a polling path ===")
    # /api/state asks this on every poll of every session. It must come from the table
    # unless the file actually moved.
    cc_web._chain_scan(force=True)
    # Deliberately sticky: a file whose mtime MOVED is still not re-read more than once
    # every few seconds, because an active transcript's mtime moves constantly and this
    # sits in the poll path. The cost is noticing a fork a few seconds late.
    (proj / f"{A}.jsonl").write_text("\n".join([turn("x"), cont(A, C)]), encoding="utf-8")
    check("a file checked a moment ago is not re-read, even though it changed",
          cc_web._chain_check_file(proj / f"{A}.jsonl") == B, "the rate limit is the cost control")
    cc_web._chain_checked_at = {}
    check("...and once the window passes, the new link is picked up",
          cc_web._chain_check_file(proj / f"{A}.jsonl") == C)
    write(A, [turn("旧的那份"), cont(A, B)])
    cc_web._chain_checked_at = {}; cc_web._chain_check_file(proj / f"{A}.jsonl", force=True)

    t0 = time.monotonic()
    for _ in range(300):
        cc_web._chain_check_file(proj / f"{A}.jsonl")
    check("300 checks of an unchanged file cost ~nothing",
          time.monotonic() - t0 < 0.25, f"{time.monotonic() - t0:.3f}s")

    print("=== what the server tells the browser ===")
    src = open(os.path.join(ROOT, "cc_web.py"), encoding="utf-8").read()
    st = src[src.index("async def get_state("):]
    st = st[:st.index("# ---------------------------------------------------------------------------")]
    check("/api/state carries the new id when this session was forked away",
          '"continued_in": continued_in or None,' in st and "_chain_live_tail(claude_session_id)" in st)
    check("...and codex is left out of it", 'if not IS_CODEX:' in st)

    print("=== the browser follows it without touching the terminal ===")
    idx = open(INDEX, encoding="utf-8").read()
    fork = idx[idx.index("async function followFork"):]
    fork = fork[:fork.index("function showForkNotice")]
    check("the poll OFFERS the switch before reading anything else out of a dead file",
          "if (m.continued_in && m.continued_in !== sid) { offerFork(m.continued_in); return; }" in idx)
    offer = idx[idx.index("function offerFork"):idx.index("let _forkSwitching")]
    # Offer, not act: following CLOSES the chip you are looking at, so it waits for a tap.
    check("...and the offer itself touches nothing — it is a bar with a button",
          "warnEl.appendChild(go)" in offer and "/api/attach" not in offer, "it switched on its own")
    check("...asked once per new id", "_forkAsked === newSid" in offer)
    check("...and it stops polling the file that has stopped growing",
          "stopHeartbeat();" in offer and "clearTimeout(pollTimer)" in offer)
    check("it attaches to the new id", '"/api/attach"' in fork)
    check("...and only accepts a clean bind", 'data.result !== "bound"' in fork)
    # The dangerous shape: attach → not_running → "resume it?" → a SECOND tab on a
    # conversation that is already running.
    check("...never resumes, never opens a tab, never exits anything",
          not re.search(r"/api/(resume|exit|close)", fork), "a terminal action in the fork path")
    check("the old id is let go on the server, after the new one is bound",
          '"/api/detach"' in fork and fork.index('"/api/attach"') < fork.index('"/api/detach"'))
    check("the view is reset so the old file's entries do not linger",
          "entryCache = []" in fork and "transcriptEl.innerHTML" in fork)
    # "自动close 当前tab, 然后打开同pid 背后的那个新的" — and in that order, because
    # closeTab() on the session you are VIEWING falls through to the next tab instead.
    check("the old web tab is closed, after the new one is open",
          "closeTab(oldSid)" in fork
          and fork.index("enterTranscript(newSid, label)") < fork.index("closeTab(oldSid)"),
          "closing first would land you on some other session")
    check("...and it re-attaches in place rather than reloading the page",
          "enterTranscript(newSid, label)" in fork and "location.reload" not in fork)
    check("one switch at a time", "_forkSwitching" in fork)
    notice = idx[idx.index("function showForkNotice"):][:700]
    check("it says what happened, and says it after the view resets",
          "已切到" in notice
          and idx.index("enterTranscript(newSid, label)") < idx.index("showForkNotice(newSid, true)"))

    print("=== binding the live id: the pane reports its ANCESTOR ===")
    # The failure this caused, twice over: /api/attach answered "not_running" and
    # /api/state answered 409 for a conversation running in front of you. The bridge
    # reports ONE pid per pane and after a fork that is the parent, whose store record
    # still names the old id — so matching pids finds nothing.
    class _Ref:
        def __init__(self, pid): self.pid = pid; self.cwd = ""; self.claude_session_id = ""
    store = cc_web.CLAUDE_SESSIONS_DIR
    store.mkdir(parents=True, exist_ok=True)
    me = os.getpid()
    (store / f"{me}.json").write_text(json.dumps(
        {"sessionId": A, "pid": me, "startedAt": int(cc_web._pid_start_cached(me) * 1000)}),
        encoding="utf-8")
    cc_web._chain_checked_at = {}; cc_web._chain_scanned = {}
    # The chain here is A → B → C, and the pane's record names A.
    ref, via = cc_web._ref_continuing_into([_Ref(me)], C)
    check("the pane whose record names an ancestor is found for the LIVE id",
          ref is not None and via == A, f"{ref} via {via[:8] if via else ''}")
    check("...not for a middle link, which is as dead as the first",
          cc_web._ref_continuing_into([_Ref(me)], B)[0] is None)
    check("...nor for the id it already reports (the pid lookup covers that)",
          cc_web._ref_continuing_into([_Ref(me)], A)[0] is None)
    check("...and not for a session it has nothing to do with",
          cc_web._ref_continuing_into([_Ref(me)], "11111111-2222-3333-4444-555555555555")[0] is None)
    src_attach = src[src.index("async def post_attach") if "async def post_attach" in src
                     else src.index("auto_bind_reason")]
    check("attach uses it, right after the pid lookup it fell through",
          "_ref_continuing_into(refs, sid)" in src and "claude_session_store_forked" in src)
    check("...and so does autobind", src.count("_ref_continuing_into(refs, sid)") >= 2,
          str(src.count("_ref_continuing_into(refs, sid)")))
    # The binding is stored under the LIVE id but its pid is the parent's, so the
    # verifier has to accept an ancestor or it would reject what it just bound.
    vb = src[src.index("def verify_binding"):][:1200]
    check("...and verify_binding accepts a store record naming an ancestor",
          "_chain_tail(sid) != b.claude_session_id" in vb)

    print("=== /api/session-chain, for everything that is not the browser ===")
    ep = src[src.index("def get_session_chain"):]
    ep = ep[:ep.index("@app.get(\"/api/input-state\"")]
    check("any id in the chain resolves to the live tail",
          "_chain_live_tail(sid)" in ep and '"tail": tail' in ep)
    check("...a PREFIX too, because that is what gets written down",
          "k.startswith(sid)" in ep and "len(hits) == 1" in ep,
          "ask-peer passes 8 hex chars")
    check("...and it says whether the id moved", '"forked": tail != sid' in ep)

    print("=== ask-peer sends to the live one, and says so ===")
    peer = open(os.path.join(ROOT, "skills", "ask-peer-claude-code", "ask_peer.py"),
                encoding="utf-8").read()
    res = peer[peer.index("def _resolve_to"):peer.index("def _memo_and_check")]
    check("a full id that matches no live tab is looked up in the chain",
          "/api/session-chain?sid=" in res and "_forked(to)" in res)
    check("...and so is a prefix that matches nothing", res.count("_forked(") >= 3,
          str(res.count("_forked(")))
    check("the tail is only accepted if it is actually live here",
          "tail in sids" in res, "otherwise the search cannot move to the next host")
    check("the caller is told the id moved, on every result shape",
          peer.count('"note_id": moved_note') >= 5, str(peer.count('"note_id": moved_note')))
    check("...including the one that carries a reply",
          '"status": status, "host": host, "to": full, "note_id": moved_note' in peer)

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
