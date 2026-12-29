# Model selection

The default in `model_sources.json` is local Granite. Start the model server separately.
Explicit `--model` and `--base-url` keep working on the cluster. Local mode otherwise
uses SERVED_NAME and BASE_URL or the JSON defaults. Local authentication uses API_KEY.

For an OpenAI-compatible chat API, set CD_API_BASE_URL (including /v1), CD_API_MODEL
and CD_API_KEY in the shell or secret manager. Keep credentials out of the JSON,
URL and command line. Set CD_API_CONTEXT to the actual context limit in tokens if
the model listing omits it. Use an approved provider for prompts and tool results.

```sh
python -m CausalDiagnosis experiments run-episodes --agent causal --servers aob --config static --seeds 1 --model-source api
```

Omit the last two arguments for local mode. Use --no-diagnostics for the same
controller without diagnostic advice, or --agent plan_execute for Plan-Execute.
Use --judge none (default). The API must accept temperature, max_tokens and
any requested structured output format.

Provider usage supplies actual token counts. CD_API_COUNT=tokenize uses a
compatible /tokenize endpoint for preflight. The default bytes mode estimates
the prompt as UTF-8 bytes plus 32 and may compact earlier than the actual
tokenizer. API chat defaults to 2048 output tokens unless CD_AGENT_CHAT_MAX_TOKENS
overrides it. Paper agents send the original prompt as one user message and
detect stop strings locally, which may consume extra tokens. Local paper agents
keep native completions. External runs skip SGLang cache administration, include
network time on wall-clock rows and are marked development only.
