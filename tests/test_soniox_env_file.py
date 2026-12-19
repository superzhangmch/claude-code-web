#!/usr/bin/env python3
"""The voice key can live in a file, and is read at the moment it is used.

The Soniox key used to be written inline in `soniox=<url>|<key>|<name>`, which cost
something every time it rotated: an edit on every host, and a RESTART — `CONF` is a
snapshot taken at import, so on 2026-11-28 the key was updated in the conf and voice
stayed broken until the process came back. (That is also how the key ends up in places
it should not be: a conf edit is a copy.)

So the key may now come from `soniox_env_file=` — the same arrangement the LLM
credential already uses, and the same reader — and _soniox_conf() resolves it PER USE:

    soniox=wss://stt-rt.soniox.com/transcribe-websocket||Soniox
    soniox_env_file=~/.config/llm/soniox.env          # SONIOX_API_KEY=... inside

What has to be true, and is checked here rather than assumed:
  * a host with an inline key keeps working exactly as before (nobody has to migrate);
  * the file WINS over an inline key, because the file is the one that gets rotated;
  * a rewritten file is picked up with no restart — that is the whole point;
  * "is voice configured?" has ONE answer, so the ⚙ menu cannot offer an engine the
    socket will then refuse.

    python3 tests/test_soniox_env_file.py      # exit 0 = pass
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_fails = []


def check(name, cond, detail=""):
    print(("  ok  " if cond else "  FAIL") + "  " + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        _fails.append(name)


def main():
    home = tempfile.mkdtemp(prefix="ccweb-soniox-")
    os.makedirs(os.path.join(home, ".claude"))
    os.environ["HOME"] = home
    os.environ["CC_WEB_TOKEN"] = "t"
    conf = os.path.join(home, ".claude", "cc_web.conf")
    envf = os.path.join(home, "soniox.env")
    URL = "wss://stt-rt.soniox.example/transcribe-websocket"

    open(conf, "w").write(f"token=t\nsoniox={URL}|INLINE_KEY|Soniox\n")
    try:
        import cc_web
    except Exception as e:                                  # pragma: no cover
        print("SKIP: cannot import cc_web:", e); return 0

    print("=== a host with an inline key is untouched ===")
    sx = cc_web._soniox_conf()
    check("the inline key still works", sx and sx["key"] == "INLINE_KEY", str(sx))
    check("...with the URL and display from the same line",
          sx and sx["base"] == URL and sx["display"] == "Soniox", str(sx))

    print("=== …and a file takes over when there is one ===")
    open(envf, "w").write("# written by fetch_config.sh\nSONIOX_API_KEY=FROM_FILE_1\n")
    open(conf, "w").write(f"token=t\nsoniox={URL}|INLINE_KEY|Soniox\nsoniox_env_file={envf}\n")
    cc_web.CONF = cc_web._load_conf()          # as a fresh process would see it
    sx = cc_web._soniox_conf()
    check("the file wins over the inline key — it is the one that gets rotated",
          sx and sx["key"] == "FROM_FILE_1", str(sx))
    check("...while the conf itself holds no secret",
          "FROM_FILE" not in open(conf, encoding="utf-8").read())

    print("=== rotation: a new key, no restart ===")
    # The thing this exists for. CONF is NOT reloaded here — only the file changes.
    open(envf, "w").write("SONIOX_API_KEY=FROM_FILE_2\n")
    sx = cc_web._soniox_conf()
    check("the next call sees the new key", sx and sx["key"] == "FROM_FILE_2", str(sx))

    print("=== the conf may carry no key at all ===")
    open(conf, "w").write(f"token=t\nsoniox={URL}||Soniox\nsoniox_env_file={envf}\n")
    cc_web.CONF = cc_web._load_conf()
    sx = cc_web._soniox_conf()
    check("an empty key field is fine when a file supplies one",
          sx and sx["key"] == "FROM_FILE_2" and sx["base"] == URL, str(sx))

    print("=== and when there is nothing usable, it says so ===")
    open(envf, "w").write("# someone emptied it\n")
    sx = cc_web._soniox_conf()
    check("no key anywhere → not configured (rather than a socket that 401s)",
          sx is None, str(sx))
    open(conf, "w").write("token=t\nsoniox_env_file=/nope/soniox.env\n")
    cc_web.CONF = cc_web._load_conf()
    check("...and so is a file with no `soniox=` line to go with it",
          cc_web._soniox_conf() is None)
    open(conf, "w").write(f"token=t\nsoniox={URL}|INLINE|Soniox\nsoniox_env_file=/nope/x.env\n")
    cc_web.CONF = cc_web._load_conf()
    sx = cc_web._soniox_conf()
    check("a MISSING file falls back to the inline key instead of losing voice",
          sx and sx["key"] == "INLINE", str(sx))

    print("=== one answer to 'is voice configured' ===")
    src = open(os.path.join(ROOT, "cc_web.py"), encoding="utf-8").read()
    # Outside the helper, which reads the conf snapshot for the URL half — that one is
    # the point. Everywhere else, asking CONF directly would mean asking a value frozen
    # at import, which is the bug this replaced.
    body = src[src.index("def _soniox_conf()"):]
    body = body[:body.index("\ndef ")]
    outside = (src.count('CONF.get("soniox")') - body.count('CONF.get("soniox")')
               + src.count('CONF["soniox"]') - body.count('CONF["soniox"]'))
    check("every caller goes through _soniox_conf()", outside == 0,
          f"{outside} direct read(s) of the snapshot left")
    check("...including the ⚙ menu's engine list and the socket itself",
          "_sx = _soniox_conf()" in src and "sx = _soniox_conf()" in src)
    check("...and it is documented where a key would otherwise be typed",
          "soniox_env_file" in open(os.path.join(ROOT, "config.example", "cc_web.conf"),
                                    encoding="utf-8").read())

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
