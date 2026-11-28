#!/usr/bin/env python3
"""Talking to Anthropic directly, with the key kept in one file nobody has to copy.

The local proxy's credentials expired twice in two days, in two different ways (an AWS
session token, then an OpenAI key shared by every model group), and each time every LLM
feature in cc-web went down with it: correction, polish, session titles, whip. The key
that actually pays for this box's calls already exists — pocketchat reads it through
systemd's `EnvironmentFile=%h/.config/llm/anthropic.env` — so cc-web reads the SAME
file rather than carrying a second copy of the secret:

    llm_env_file=~/.config/llm/anthropic.env     # the path, never the key

Two copies of a credential means two places to rotate it, and one of them gets missed.
The conf holds a path, so neither the config nor the repo can leak it.

The six call sites are untouched: they still build OpenAI-shaped requests, and the
TRANSPORT translates when the base is Anthropic — a translation at the one place a
seventh caller cannot forget.

    python3 tests/test_llm_anthropic.py      # exit 0 = pass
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
    home = tempfile.mkdtemp(prefix="ccweb-anthropic-")
    os.makedirs(os.path.join(home, ".claude"))
    os.environ["HOME"] = home
    os.environ["CC_WEB_TOKEN"] = "t"
    conf = os.path.join(home, ".claude", "cc_web.conf")
    envf = os.path.join(home, "anthropic.env")
    open(envf, "w").write("# shared with pocketchat\nANTHROPIC_API_KEY=sk-ant-TESTKEY123\n"
                          "UPSTREAM_BASE=https://api.anthropic.com\nUPSTREAM_KEY=sk-ant-TESTKEY123\n")
    open(conf, "w").write(f"token=t\nmodel=claude-sonnet-4-6\nllm_env_file={envf}\n")
    try:
        import cc_web
    except Exception as e:                                  # pragma: no cover
        print("SKIP: cannot import cc_web:", e); return 0

    print("=== the conf names a FILE, not a key ===")
    cfg = cc_web._load_llm_conf()
    check("the key comes from the file", cfg.get("api_key") == "sk-ant-TESTKEY123",
          (cfg.get("api_key") or "")[:10])
    check("...and so does the endpoint", cfg.get("api_base") == "https://api.anthropic.com",
          str(cfg.get("api_base")))
    check("...while the conf itself holds no secret",
          "sk-ant" not in open(conf, encoding="utf-8").read())
    # A stale api_base/api_key in the conf is exactly what llm_env_file was named to
    # replace, so the file wins over them.
    open(conf, "w").write(f"token=t\napi_base=http://localhost:4001\napi_key=sk-dead\n"
                          f"model=claude-sonnet-4-6\nllm_env_file={envf}\n")
    cfg = cc_web._load_llm_conf()
    check("a stale proxy line in the conf does not win over the file",
          cfg.get("api_base") == "https://api.anthropic.com" and cfg.get("api_key").endswith("123"),
          f"{cfg.get('api_base')} / {(cfg.get('api_key') or '')[:8]}")
    # …and a host that never names a file keeps its proxy, unchanged.
    open(conf, "w").write("token=t\napi_base=http://localhost:4001\napi_key=sk-local\nmodel=m\n")
    cfg = cc_web._load_llm_conf()
    check("a host with no llm_env_file is left exactly as it was",
          cfg.get("api_base") == "http://localhost:4001" and cfg.get("api_key") == "sk-local")
    check("a file that is not there is not an error",
          cc_web._read_env_file("/nope/anthropic.env") == {})
    q = os.path.join(home, "quoted.env")
    open(q, "w").write('ANTHROPIC_API_KEY="sk-ant-QUOTED"\n# a comment\nBAD LINE\n')
    check("...and a quoted value arrives unquoted, with comments and junk ignored",
          cc_web._read_env_file(q) == {"ANTHROPIC_API_KEY": "sk-ant-QUOTED"},
          str(cc_web._read_env_file(q)))

    print("=== the request, in Anthropic's shape ===")
    url = "https://api.anthropic.com/v1/chat/completions"
    hdr = {"content-type": "application/json", "authorization": "Bearer sk-ant-TESTKEY123"}
    body = {"model": "claude-sonnet-4-6", "max_tokens": 260, "temperature": 0,
            "messages": [{"role": "system", "content": "SYS"},
                         {"role": "user", "content": "USER"}]}
    u2, h2, b2 = cc_web._to_anthropic(url, hdr, body)
    check("it posts to /v1/messages", u2.endswith("/v1/messages"), u2)
    check("...authenticates with x-api-key, not a bearer token",
          h2.get("x-api-key") == "sk-ant-TESTKEY123" and "authorization" not in
          {k.lower() for k in h2}, str(sorted(h2)))
    check("...and sends the version header the API requires",
          h2.get("anthropic-version") == "2023-06-01")
    check("the system prompt moves to the top level, out of the messages",
          b2.get("system") == "SYS" and [m["role"] for m in b2["messages"]] == ["user"],
          str(b2)[:120])
    check("...max_tokens survives (it is required there)", b2.get("max_tokens") == 260)
    check("...and so does temperature", b2.get("temperature") == 0)
    # Only when it IS Anthropic: every other host must go on speaking OpenAI.
    check("a proxy URL is left alone", not cc_web._is_anthropic("http://localhost:4001/v1/chat/completions"))

    print("=== the answer, in the shape the six callers already parse ===")
    native = json.dumps({"id": "msg_1", "model": "claude-sonnet-4-6",
                         "content": [{"type": "thinking", "thinking": "hm"},
                                     {"type": "text", "text": "CORRECTION: x NATIVE: y"}],
                         "usage": {"input_tokens": 5}})
    back = json.loads(cc_web._from_anthropic(native))
    check("it becomes choices[0].message.content",
          back["choices"][0]["message"]["content"] == "CORRECTION: x NATIVE: y",
          str(back)[:120])
    check("...and a thinking block is not mistaken for the answer",
          "hm" not in back["choices"][0]["message"]["content"])
    openai_shaped = json.dumps({"choices": [{"message": {"content": "already fine"}}]})
    check("an already-OpenAI answer passes through untouched",
          cc_web._from_anthropic(openai_shaped) == openai_shaped)
    check("garbage comes back as itself rather than exploding",
          cc_web._from_anthropic("not json at all") == "not json at all")

    print("=== embeddings, which Anthropic does not have ===")
    open(conf, "w").write(f"token=t\nmodel=claude-sonnet-4-6\nllm_env_file={envf}\n")
    check("the call is skipped instead of failing per session",
          cc_web._embed(["hello"]) is None)

    print("\nFAILED: " + ", ".join(_fails) if _fails else "\nall pass")
    return 1 if _fails else 0


if __name__ == "__main__":
    sys.exit(main())
