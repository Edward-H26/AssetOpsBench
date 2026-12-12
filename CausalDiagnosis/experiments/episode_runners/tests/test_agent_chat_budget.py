"""The selected chat budget is visible in the run record, for both diagnostic modes."""
import pytest

from CausalDiagnosis.experiments.episode_runners.run_episodes.model_backends import router_backend


def test_agent_chat_budget_is_optional_and_recorded(monkeypatch):
    monkeypatch.setenv("API_KEY", "test")
    monkeypatch.delenv("CD_AGENT_CHAT_MAX_TOKENS", raising=False)
    assert router_backend("test").request_settings()["decoding"]["max_tokens"] is None
    monkeypatch.setenv("CD_AGENT_CHAT_MAX_TOKENS", "2048")
    assert router_backend("test").request_settings()["decoding"]["max_tokens"] == 2048
    for bad in ("", "0", "-1", "1.5"):
        monkeypatch.setenv("CD_AGENT_CHAT_MAX_TOKENS", bad)
        with pytest.raises(ValueError, match="CD_AGENT_CHAT_MAX_TOKENS"):
            router_backend("test")
