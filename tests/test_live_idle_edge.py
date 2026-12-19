#!/usr/bin/env python3
"""Coming back to a finished session must not start the live watch all over again.

Reported: "一个 session 我提问后就走了。很久后回来 realtime 还会刷新好一会儿检测到没
内容变更才退出。"

The live block watches the terminal for 30s after a turn ends, because the end of a turn
is not the end of what appears on screen — a hook runs, a background shell prints, an
auto-compact starts, claude redraws, and none of that reaches the jsonl. That window is
opened by an EDGE: the previous poll said busy, this one says idle.

An edge is two observations, and the code never checked how far apart they were. Leave
mid-answer and the tab is suspended with `busy` in memory; come back an hour later and
the first poll says idle — the same edge, for a turn that ended long ago. So the block
woke up and polled the terminal for 30 seconds to discover that nothing had changed.

The fix is one condition: the two observations have to be close. Idle polling backs off
to 60s, so a real edge is seen within that; anything longer means nobody was looking.

The decision is lifted out of the page and driven here, because it is arithmetic about
time — the kind of thing a browser test can only reproduce by actually waiting.

    python3 tests/test_live_idle_edge.py      # exit 0 = pass  (needs `node`)
"""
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


JS = r"""
__EXTRACT__
const out = [];
const T = (name, got, want) => out.push([name, got, want]);
const MIN = 60000;

// Watching it happen: polls a few seconds apart while claude works.
T("saw the turn end (5s between polls)", idleEdgeIsFresh(1000000, 1005000), true);
// The slowest honest case: an idle session backs off to 60s between polls, and a turn
// can start and end inside one of those gaps.
T("...even at the slowest idle backoff (60s)", idleEdgeIsFresh(1000000, 1060000), true);
// Away: the tab was suspended, the laptop slept, the phone locked.
T("came back after 5 minutes", idleEdgeIsFresh(1000000, 1300000), false);
T("...after an hour", idleEdgeIsFresh(1000000, 4600000), false);
// Never observed at all (a freshly opened session): there is no edge to speak of.
T("nothing observed yet", idleEdgeIsFresh(0, 1000000), false);

let bad = 0;
for (const [name, got, want] of out) {
  const ok = got === want;
  if (!ok) bad++;
  console.log((ok ? "  ok  " : "  FAIL") + "  " + name + "  [" + got + " want " + want + "]");
}
process.exit(bad ? 1 : 0);
"""


def main():
    src = open(INDEX, encoding="utf-8").read()

    print("=== the guard is on the edge, and the edge alone ===")
    check("the window still opens on a busy→idle edge",
          "_prevIdle === false && claudeIdle && idleEdgeIsFresh(" in src)
    check("...and the observation time is recorded every poll",
          "_prevIdleAt = Date.now();" in src)
    check("...and reset when the session changes, like the rest of the edge state",
          "_prevIdleSid = sid; _prevIdle = null; _prevIdleAt = 0;" in src)
    # The threshold has to be ABOVE the slowest idle poll, or a real edge gets dropped.
    m = re.search(r"const IDLE_EDGE_FRESH_MS = (\d+);", src)
    idle_max = re.search(r"const IDLE_POLL_MAX_MS = (\d+);", src)
    check("the freshness window is longer than the slowest poll gap",
          bool(m) and bool(idle_max) and int(m.group(1)) > int(idle_max.group(1)),
          f"fresh={m.group(1) if m else '?'} vs idle_max={idle_max.group(1) if idle_max else '?'}")

    node = shutil.which("node")
    if not node:
        print("SKIP (behaviour): needs node")
        print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
        return 1 if _fails else 0

    mm = re.search(r"\n  (const IDLE_EDGE_FRESH_MS = .*?\n  \})\n", src, re.S)
    if not mm:
        check("could lift idleEdgeIsFresh from the page", False)
        print("\nFAILED: " + ", ".join(_fails)); return 1

    print("=== what counts as 'I was watching' ===")
    js = JS.replace("__EXTRACT__", mm.group(1))
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as fh:
        fh.write(js); path = fh.name
    try:
        r = subprocess.run([node, path], capture_output=True, text=True)
        print(r.stdout.rstrip())
        if r.returncode:
            _fails.append("the freshness rule")
            if r.stderr:
                print(r.stderr[:800])
    finally:
        os.unlink(path)

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
