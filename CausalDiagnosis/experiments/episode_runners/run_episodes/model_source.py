"""Select the model transport before run-episodes starts any tool or model client."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from CausalDiagnosis.utils.model_reply_room import ReplyRoom, tokenize_counter


@contextmanager
def select(args):
    config = json.loads(Path(__file__).with_name("model_sources.json").read_text(encoding="utf-8"))
    source = args.model_source or config["default"]
    args.api_profile = None
    if source == "local":
        args.base_url = args.base_url or os.getenv("BASE_URL") or config["local"]["base_url"]
        args.model = args.model or os.getenv("SERVED_NAME") or config["local"]["model"]
        yield
        return
    if source != "api" or args.judge != "none":
        raise SystemExit("Use local or api. API development runs require --judge none.")
    if args.base_url:
        raise SystemExit("Set CD_API_BASE_URL instead of --base-url for the external API.")
    settings = config["api"]
    url = (os.getenv("CD_API_BASE_URL") or settings["base_url"]).strip().rstrip("/")
    parsed = urlsplit(url)
    if (not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment or
            not (parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")))):
        raise SystemExit("Set CD_API_BASE_URL to an HTTPS API root including /v1, without credentials or query.")
    args.model = args.model or os.getenv("CD_API_MODEL") or settings["model"]
    key = os.getenv("CD_API_KEY", "").strip()
    if not args.model or not key:
        raise SystemExit("API mode requires CD_API_MODEL (or --model) and CD_API_KEY.")
    length = os.getenv("CD_API_CONTEXT") or settings["context_length"]
    if length is None:
        from CausalDiagnosis.experiments.run_verification.run_ledger.serving_endpoints import endpoint_models
        cards = endpoint_models(url, key) or []
        card = next((c for c in cards if c.get("id") == args.model), {})
        length = card.get("max_model_len") or card.get("context_length")
    length = str(length)
    if not length.isdecimal() or int(length) < 1:
        raise SystemExit("Set CD_API_CONTEXT to the model context length in tokens.")
    count = os.getenv("CD_API_COUNT") or settings["count"]
    if count not in ("bytes", "tokenize"):
        raise SystemExit("CD_API_COUNT must be bytes or tokenize.")
    args.base_url = url
    args.api_profile = dict(source="api", context_length=int(length), count=count, cache_report=None,
                            cache_flush="unavailable", route="chat/completions")
    # The existing driver reads API_KEY. Do not send the local key or inherit a cluster serving record.
    saved = {k: os.environ.pop(k, None) for k in ("API_KEY", "HYD_ENDPOINT_FILE")}
    try:
        os.environ["API_KEY"] = key
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def api_room(profile, base_url, key, model):
    # Estimate for preflight only. The provider's usage remains the source of billed token counts.
    def estimate(prompt):
        return len(prompt.encode("utf-8")) + 32
    count = tokenize_counter(base_url, key, model) if profile["count"] == "tokenize" else estimate
    return ReplyRoom(profile["context_length"], count)
