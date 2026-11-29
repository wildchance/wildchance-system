import asyncio

import httpx

from services import ai_sentiment as ai


def run(c):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(c)
    finally:
        loop.close()


class _Resp:
    def __init__(self, code, body):
        self.status_code, self._body = code, body
        self.text = str(body)

    def json(self):
        return self._body


def _client(replies, seen):
    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            seen.append(json["model"])
            return replies.pop(0)
    return C


def test_retired_model_falls_back_and_success_recorded(monkeypatch):
    seen = []
    replies = [_Resp(404, {"detail": "Model not found"}),
               _Resp(200, {"choices": [{"message": {"content": "ok"}}]})]
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", "k")
    monkeypatch.setattr(ai, "NVIDIA_MODEL", "old/model")
    monkeypatch.setattr(ai, "FALLBACK_MODELS", ["new/model"])
    monkeypatch.setattr(ai, "_down_until", {"t": 0.0})
    monkeypatch.setattr(ai, "MODEL_CHAINS", {"fast": [], "deep": []})
    monkeypatch.setattr(ai, "_dead", {})
    monkeypatch.setattr(httpx, "AsyncClient", _client(replies, seen))
    assert run(ai.ask_model([{"role": "user", "content": "hi"}])) == "ok"
    assert seen == ["old/model", "new/model"] and ai.LAST["ok"] and ai.LAST["model"] == "new/model"


def test_rejected_key_reason_kept_and_cooldown(monkeypatch):
    seen = []
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", "k")
    monkeypatch.setattr(ai, "_down_until", {"t": 0.0})
    monkeypatch.setattr(httpx, "AsyncClient", _client([_Resp(401, {"detail": "Unauthorized"})], seen))
    assert run(ai.ask_model([{"role": "user", "content": "hi"}])) is None
    assert ai.LAST["status"] == 401 and "Unauthorized" in ai.LAST["error"]
    assert run(ai.ask_model([{"role": "user", "content": "hi"}])) is None and len(seen) == 1   # cooling down
    from routes import ops_check
    monkeypatch.setattr(ai, "ask_model", lambda m: asyncio.sleep(0))
    r = run(ops_check.ai_status())
    assert r["key_set"] and "rejected the key" in r["hint"]


def test_no_key_reason(monkeypatch):
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", None)
    assert run(ai.ask_model([])) is None and ai.LAST["status"] == "no key"


def test_failure_logged_once_per_hour_and_config_errors_back_off(monkeypatch):
    from services import errors
    seen, logged = [], []
    monkeypatch.setattr(errors, "record", lambda kind, where, detail="", ms=None: logged.append(detail))
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", "k")
    monkeypatch.setattr(ai, "_logged", {"key": None, "t": 0.0})
    for _ in range(3):
        monkeypatch.setattr(ai, "_down_until", {"t": 0.0})
        monkeypatch.setattr(httpx, "AsyncClient", _client([_Resp(401, {"detail": "Unauthorized"})], seen))
        run(ai.ask_model([{"role": "user", "content": "hi"}]))
    assert len(seen) == 3 and len(logged) == 1                     # 3 failures, 1 log line
    import time
    assert ai._down_until["t"] - time.time() > 5 * 3600            # bad key: back off for hours


def test_end_of_life_410_falls_back(monkeypatch):
    seen = []
    replies = [_Resp(410, {"title": "Gone", "detail": "The model 'meta/llama-3.1-8b-instruct' has reached its end of life"}),
               _Resp(200, {"choices": [{"message": {"content": "ok"}}]})]
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", "k")
    monkeypatch.setattr(ai, "NVIDIA_MODEL", "meta/llama-3.1-8b-instruct")
    monkeypatch.setattr(ai, "FALLBACK_MODELS", ["new/model"])
    monkeypatch.setattr(ai, "_down_until", {"t": 0.0})
    monkeypatch.setattr(ai, "MODEL_CHAINS", {"fast": [], "deep": []})
    monkeypatch.setattr(ai, "_dead", {})
    monkeypatch.setattr(httpx, "AsyncClient", _client(replies, seen))
    assert run(ai.ask_model([{"role": "user", "content": "hi"}])) == "ok"
    assert seen == ["meta/llama-3.1-8b-instruct", "new/model"]


def test_role_chains_skip_dead_models_and_strip_thinking(monkeypatch):
    seen = []
    replies = [_Resp(410, {"detail": "Gone"}),
               _Resp(200, {"choices": [{"message": {"content": "<think>hmm</think> brief"}}]}),
               _Resp(200, {"choices": [{"message": {"content": "again"}}]})]
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", "k")
    monkeypatch.setattr(ai, "NVIDIA_MODEL_SET", False)
    monkeypatch.setattr(ai, "MODEL_CHAINS", {"fast": ["small/a"], "deep": ["big/r", "big/s"]})
    monkeypatch.setattr(ai, "FALLBACK_MODELS", [])
    monkeypatch.setattr(ai, "_down_until", {"t": 0.0})
    monkeypatch.setattr(ai, "_dead", {})
    monkeypatch.setattr(httpx, "AsyncClient", _client(replies, seen))
    assert run(ai.ask_model([{"role": "user", "content": "x"}], role="deep")) == "brief"
    assert run(ai.ask_model([{"role": "user", "content": "x"}], role="deep")) == "again"
    assert seen == ["big/r", "big/s", "big/s"]          # the retired model is not retried
    assert ai.models_for("fast")[0] == "small/a"


def test_successful_calls_are_logged_for_distillation(monkeypatch):
    from services import ai_log
    seen = []
    monkeypatch.setattr(ai_log, "_rows", [])
    monkeypatch.setattr(ai_log, "_loaded", {"done": True})
    monkeypatch.setattr(ai_log, "FLUSH_EVERY", 10 ** 6)
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", "k")
    monkeypatch.setattr(ai, "NVIDIA_MODEL_SET", False)
    monkeypatch.setattr(ai, "MODEL_CHAINS", {"fast": ["m/x"], "deep": []})
    monkeypatch.setattr(ai, "FALLBACK_MODELS", [])
    monkeypatch.setattr(ai, "_down_until", {"t": 0.0})
    monkeypatch.setattr(ai, "_dead", {})
    monkeypatch.setattr(httpx, "AsyncClient", _client([_Resp(200, {"choices": [{"message": {"content": "bull"}}]})], seen))
    assert run(ai.ask_model([{"role": "user", "content": "gold?"}])) == "bull"
    r = run(ai_log.rows())[-1]
    assert r["model"] == "m/x" and r["job"] == "fast" and r["reply"] == "bull" and r["messages"][0]["content"] == "gold?"
    assert ai_log.stats()["fast:m/x"]["calls"] == 1


def test_live_model_list_drops_unserved_names_and_adds_discovered(monkeypatch):
    monkeypatch.setattr(ai, "NVIDIA_MODEL_SET", False)
    monkeypatch.setattr(ai, "NVIDIA_MODEL", "meta/llama-3.3-70b-instruct")
    monkeypatch.setattr(ai, "MODEL_CHAINS", {"fast": ["gone/model", "meta/llama-3.3-70b-instruct"], "deep": []})
    monkeypatch.setattr(ai, "FALLBACK_MODELS", [])
    monkeypatch.setattr(ai, "_dead", {})
    monkeypatch.setattr(ai, "_avail", {"t": 1e18, "ids": [
        "nvidia/nv-embedqa-e5-v5", "meta/llama-3.3-70b-instruct", "qwen/qwen3-32b", "nvidia/llama-3.1-nemoguard-8b"]})
    m = ai.models_for("fast")
    assert m[0] == "meta/llama-3.3-70b-instruct" and "gone/model" not in m
    assert "qwen/qwen3-32b" in m and not any("embed" in x or "guard" in x for x in m)
    monkeypatch.setattr(ai, "_avail", {"t": 0.0, "ids": []})          # list unknown → chains as-is
    assert ai.models_for("fast")[0] == "gone/model"


def test_slow_model_timeout_tries_next_without_global_cooldown(monkeypatch):
    seen = []

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            raise httpx.ConnectError("no list")

        async def post(self, url, headers=None, json=None):
            seen.append(json["model"])
            if json["model"] == "big/slow":
                raise httpx.ReadTimeout("slow")
            return _Resp(200, {"choices": [{"message": {"content": "[]"}}]})
    monkeypatch.setattr(httpx, "AsyncClient", C)
    monkeypatch.setattr(ai, "NVIDIA_API_KEY", "k")
    monkeypatch.setattr(ai, "NVIDIA_MODEL_SET", False)
    monkeypatch.setattr(ai, "MODEL_CHAINS", {"fast": [], "deep": ["big/slow", "big/ok"]})
    monkeypatch.setattr(ai, "FALLBACK_MODELS", [])
    monkeypatch.setattr(ai, "_down_until", {"t": 0.0})
    monkeypatch.setattr(ai, "_dead", {})
    monkeypatch.setattr(ai, "_avail", {"t": 0.0, "ids": []})
    assert run(ai.ask_model([{"role": "user", "content": "x"}], role="deep")) == "[]"
    assert seen == ["big/slow", "big/ok"] and ai._down_until["t"] == 0.0


def test_backup_route_answers_when_nvidia_gives_nothing(monkeypatch):
    seen = []

    async def nvidia_down(messages, role="fast"):
        return None
    monkeypatch.setattr(ai, "_ask_nvidia", nvidia_down)
    monkeypatch.setattr(ai, "AI_FALLBACK_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(ai, "AI_FALLBACK_KEY", "k")
    monkeypatch.setattr(ai, "AI_FALLBACK_MODELS", ["first/model", "second/model"])
    replies = [_Resp(200, {"choices": [{"message": {"content": ""}}]}),             # empty → next model
               _Resp(200, {"choices": [{"message": {"content": "<think>x</think> bullish"}}]})]

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            seen.append((url, json["model"], headers.get("Authorization")))
            return replies.pop(0)
    monkeypatch.setattr(httpx, "AsyncClient", C)
    assert run(ai.ask_model([{"role": "user", "content": "gold?"}])) == "bullish"
    assert seen[0][0] == "https://api.groq.com/openai/v1/chat/completions" and seen[0][2] == "Bearer k"
    assert [m for _, m, _ in seen] == ["first/model", "second/model"]
    assert ai.LAST_ROUTE["route"] == "fallback" and ai.LAST_FALLBACK["ok"] and ai.LAST_FALLBACK["model"] == "second/model"


def test_no_backup_configured_returns_none(monkeypatch):
    async def nvidia_down(messages, role="fast"):
        return None
    monkeypatch.setattr(ai, "_ask_nvidia", nvidia_down)
    monkeypatch.setattr(ai, "AI_FALLBACK_URL", "")
    assert run(ai.ask_model([{"role": "user", "content": "x"}])) is None and ai.fallback_url() is None


def test_backup_route_skips_a_retired_model_and_uses_the_live_list(monkeypatch):
    posted = []

    async def nvidia_down(messages, role="fast"):
        return None

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            assert url == "https://api.groq.com/openai/v1/models"
            return _Resp(200, {"data": [{"id": "whisper-large-v3"}, {"id": "llama-4-scout-17b"}, {"id": "qwen3-32b"}]})

        async def post(self, url, headers=None, json=None):
            posted.append(json["model"])
            return _Resp(200, {"choices": [{"message": {"content": "ok"}}]})
    monkeypatch.setattr(ai, "_ask_nvidia", nvidia_down)
    monkeypatch.setattr(ai, "AI_FALLBACK_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(ai, "AI_FALLBACK_KEY", "k")
    monkeypatch.setattr(ai, "AI_FALLBACK_MODELS", ["llama-3.3-70b-versatile"])      # retired at the provider
    monkeypatch.setattr(ai, "_fb_models", {"t": 0.0, "ids": []})
    monkeypatch.setattr(httpx, "AsyncClient", C)
    assert run(ai.ask_model([{"role": "user", "content": "x"}])) == "ok"
    assert posted == ["llama-4-scout-17b"]                                           # live chat model, not whisper
    assert ai.LAST_FALLBACK["available"] == ["llama-4-scout-17b", "qwen3-32b"]
