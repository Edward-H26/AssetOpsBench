"""Exercise both transports against a loopback chat service, without a provider key."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from CausalDiagnosis.experiments.episode_runners.run_episodes import command_line, model_source, model_backends
from CausalDiagnosis.experiments.episode_runners.run_episodes.play_one_episode import EpisodeRunner


@pytest.fixture
def api(monkeypatch):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), body))
            reply = {"id": "test", "model": "demo", "created": 1, "object": "chat.completion",
                     "choices": [{"index": 0, "message": {"role": "assistant", "content": "yes\nAction extra"},
                                  "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}}
            raw = json.dumps({"count": 12} if self.path.endswith("/tokenize") else reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        monkeypatch.setenv("CD_API_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1/")
        monkeypatch.setenv("CD_API_KEY", "test-only")
        monkeypatch.setenv("CD_API_CONTEXT", "131072")
        monkeypatch.setenv("CD_API_MODEL", "demo")
        monkeypatch.setenv("API_KEY", "local-only")
        monkeypatch.delenv("CD_API_COUNT", raising=False)
        monkeypatch.delenv("CD_AGENT_CHAT_MAX_TOKENS", raising=False)
        try:
            yield requests
        finally:
            server.shutdown()
            thread.join()


def options(*args):
    return command_line.build_parser().parse_args(["--agent", "causal", *args])


def test_local_default_does_not_use_external_key(api, monkeypatch):
    for name in ("BASE_URL", "SERVED_NAME"):
        monkeypatch.delenv(name, raising=False)
    args = options()
    with model_source.select(args):
        assert (args.base_url, args.model) == ("http://127.0.0.1:30000/v1", "granite-3.3-8b-instruct")
        assert args.api_profile is None and os.environ["API_KEY"] == "local-only"
    cluster = options("--base-url", "http://localhost:9999/v1", "--model", "cluster")
    with model_source.select(cluster):
        assert cluster.model == "cluster" and cluster.base_url.endswith(":9999/v1")
    assert not api


@pytest.mark.parametrize("count", ["bytes", "tokenize"])
def test_chat_backend_usage_and_context(api, monkeypatch, count):
    monkeypatch.setenv("CD_API_COUNT", count)
    args = options("--model-source", "api")
    with model_source.select(args):
        backend = model_backends.router_backend(args.model, args.base_url, api_profile=args.api_profile)
        assert backend.request_fits("hello")
        answer = backend.generate_with_usage("hello")
        assert (answer.text, answer.input_tokens, answer.output_tokens) == ("yes\nAction extra", 12, 4)
        assert EpisodeRunner.flush_cache(SimpleNamespace(served=args.api_profile), None, None) is None
        assert "test-only" not in repr(args)
    assert [p for p, _, _ in api] == (["/v1/tokenize"] if count == "tokenize" else []) + ["/v1/chat/completions"]
    assert api[-1][1] == "Bearer test-only" and api[-1][2]["max_tokens"] == 2048
    assert os.environ["API_KEY"] == "local-only"


def test_paper_chat_adapter_preserves_stop(api):
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.Agent_As_Tool_Paper.text_completion_route import CompletionRoute
    from CausalDiagnosis.frameworks.AssetOpsBench.agents.agent_runs import _variant
    args = options("--model-source", "api")
    with model_source.select(args):
        route = CompletionRoute(args.base_url, os.environ["API_KEY"], args.model)
        try:
            runner = SimpleNamespace(served=args.api_profile, base_url=args.base_url, served_model=args.model, variant={})
            route.chat_room = _variant(runner)["api_room"]
            assert route.context_length() == 131072 and route.count_tokens("hello") > 0
            result = route.generate("hello", stop=["\nAction"])
            assert result["generated_text"] == "yes\nAction" and result["stop_reason"] == "stop_sequence"
            assert result["generated_token_count"] == 4
        finally:
            route.close()
    assert len(api) == 1
    assert api[0][2] == dict(model="demo", temperature=0.0, max_tokens=500, messages=[dict(role="user", content="hello")])


@pytest.mark.parametrize("field,value", [("KEY", ""), ("CONTEXT", "0"), ("BASE_URL", "https://example.com/v1?key=abc")])
def test_invalid_api_config_fails_before_network(api, monkeypatch, field, value):
    monkeypatch.setenv("CD_API_" + field, value)
    with pytest.raises(SystemExit), model_source.select(options("--model-source", "api")):
        pytest.fail("invalid profile")
    assert not api and os.environ["API_KEY"] == "local-only"


def test_api_discovers_only_requested_model_context(api, monkeypatch):
    from CausalDiagnosis.experiments.run_verification.run_ledger import serving_endpoints
    monkeypatch.delenv("CD_API_CONTEXT")
    monkeypatch.setattr(serving_endpoints, "endpoint_models", lambda url, key: [
        {"id": "wrong", "max_model_len": 100}, {"id": "demo", "context_length": 65536}])
    args = options("--model-source", "api")
    with model_source.select(args):
        assert args.api_profile["context_length"] == 65536
