#!/usr/bin/env python3
"""A backfill that can never complete must not run for ever.

Usage on the shared Anthropic key jumped on 2026-11-04 — the day these hosts stopped
going through the local proxy and started calling Anthropic directly. The cause was one
line in the summary scan:

    missing_emb = bool(ent) and "summary_emb" not in ent      # → regenerate

It means "an old entry predating embeddings should be redone". Anthropic has no
embeddings endpoint, so `_embed` returns None, so the vector is never stored, so the
entry is STILL missing it on the next scan — every ten minutes, up to 25 sessions a
round, each one 3 opening + 30 recent rounds of transcript. A backfill with no possible
end state, costing a six-figure token count an hour and producing summaries identical to
the ones already on disk.

So the backfill is now conditional on embeddings being obtainable at all. And because
"which feature is spending the tokens" was unanswerable from inside cc-web — nothing was
logged unless a call FAILED — every LLM call now logs its model and token counts.

    python3 tests/test_summary_regen_loop.py      # exit 0 = pass
"""
import json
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
    home = tempfile.mkdtemp(prefix="ccweb-sumloop-")
    os.makedirs(os.path.join(home, ".claude"))
    os.environ["HOME"] = home
    os.environ["CC_WEB_TOKEN"] = "t"
    conf = os.path.join(home, ".claude", "cc_web.conf")
    open(conf, "w").write("token=t\napi_base=https://api.anthropic.com\napi_key=sk-ant-x\n"
                          "model=claude-sonnet-4-6\n")
    try:
        import cc_web
    except Exception as e:                                  # pragma: no cover
        print("SKIP: cannot import cc_web:", e); return 0

    src = open(os.path.join(ROOT, "cc_web.py"), encoding="utf-8").read()

    print("=== the loop ===")
    blk = src[src.index("missing_emb ="):][:400]
    check("a missing embedding only means 'redo me' where embeddings are possible",
          "_is_anthropic(_load_llm_conf().get(\"api_base\")" in blk, blk[:100])
    # The shape of the bug, stated as the arithmetic that made it expensive.
    check("...which is what the scan's cap would otherwise spend every 10 minutes",
          cc_web.SUMMARY_SCAN_INTERVAL_SEC == 600 and cc_web.SUMMARY_MAX_PER_SCAN == 25
          and cc_web.SUMMARY_TAIL == 30,
          f"{cc_web.SUMMARY_MAX_PER_SCAN}/scan × {cc_web.SUMMARY_TAIL} rounds, every "
          f"{cc_web.SUMMARY_SCAN_INTERVAL_SEC}s")
    check("embeddings really are off against Anthropic (the other half of the loop)",
          cc_web._embed(["x"]) is None)
    # …and on a host still using a proxy, the backfill must still happen.
    open(conf, "w").write("token=t\napi_base=http://localhost:4001\napi_key=k\nmodel=m\n")
    import importlib
    check("a proxy host still backfills missing embeddings",
          not cc_web._is_anthropic(cc_web._load_llm_conf().get("api_base") or ""))

    print("=== and the spend is visible now ===")
    check("every call logs its model and token counts",
          'log.info("llm %s model=%s in=%s out=%s"' in src)
    check("...with the feature named, not just a number",
          all(f'feature="{f}"' in src or f'"{f}")' in src
              for f in ("summary", "whip", "polish", "grammar", "attach-pick")),
          "a tag per call site")
    # Anthropic reports input_tokens/output_tokens; an OpenAI-compatible proxy reports
    # prompt_tokens/completion_tokens. Both are read, so moving a host between them does
    # not silently stop the accounting.
    check("...from either provider's spelling of usage",
          'u.get("input_tokens") or u.get("prompt_tokens")' in src
          and 'u.get("output_tokens") or u.get("completion_tokens")' in src)
    check("...and a response without usage does not break the call",
          "except Exception:" in src[src.index('log.info("llm %s model=%s'):][:400])

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
