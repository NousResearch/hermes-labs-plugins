# output-ceiling

A Hermes Agent plugin that bounds output tokens per model call and, optionally, per turn.

Hermes sends no output-token cap when the provider profile and `agent.max_tokens` leave it unset. On
aggregators such as OpenRouter that means the provider's `top_provider.max_completion_tokens` applies,
which can be hundreds of thousands of tokens. Hermes' existing guards do not bound that: the stale
detector and request timeout reset on every chunk, `agent.stream_max_lifetime` is opt-in and
wall-clock only, and empty-response guards only cover empty replies.

This plugin uses the public `llm_request` and `llm_execution` middleware to put a real, provider-side
cap on every main-loop request, so the provider stops the stream at a configured token count.

## Install

```bash
hermes plugins install NousResearch/hermes-labs-plugins#output-ceiling --enable
```

Or copy this directory into `~/.hermes/plugins/output-ceiling` and enable it:

```yaml
plugins:
  enabled:
    - output-ceiling
```

Settings live under `plugins.entries.output-ceiling.settings` (the legacy `config` subtree is read
as a fallback).

## Settings

| Key | Type | Default | Meaning |
|---|---|---|---|
| `max_output_tokens` | int | `16384` | Output-token ceiling per main-loop model call. `0` disables the per-call ceiling. |
| `provider_limits` | dict | `{}` | Provider id -> ceiling, e.g. `{"openrouter": 8192}`. Keys are case-insensitive. `0` disables the ceiling for that provider. |
| `model_limits` | dict | `{}` | Model or `"provider:model"` -> ceiling, e.g. `{"moonshotai/kimi-k3.1-pro": 4096}` or `{"openrouter:moonshotai/kimi-k3.1-pro": 4096}`. `0` disables the ceiling for that match. |
| `turn_output_budget` | int | `0` | Total output tokens across all main-loop calls in one turn. `0` disables. Each call is capped to what remains; later calls in the turn are held once it is used. |
| `clamp_existing` | bool | `false` | Also lower an output cap Hermes or the provider already set when it exceeds the ceiling. Off by default so Hermes' truncation-retry boosts are left alone. |

Example:

```yaml
plugins:
  enabled:
    - output-ceiling
  entries:
    output-ceiling:
      settings:
        max_output_tokens: 16384
        provider_limits:
          openrouter: 8192
        model_limits:
          "openrouter:moonshotai/kimi-k3.1-pro": 4096
        turn_output_budget: 60000
```

Precedence for the per-call ceiling: `"provider:model"` limit > model limit > provider limit >
`max_output_tokens`. A `0` entry disables the ceiling for that exact match rather than falling
through.

Invalid settings (negative numbers, wrong types) log one warning and fall back to the default; they
never fail a request.

## What it does

`llm_request` (request rewrite):

- When the request has no output cap, adds one in the key the endpoint expects:
  - `anthropic_messages`: `max_tokens`
  - `codex_responses`: `max_output_tokens`
  - `bedrock_converse`: `inferenceConfig.maxTokens` (other `inferenceConfig` keys preserved)
  - `chat_completions`: `max_completion_tokens` for native OpenAI / Azure OpenAI hosts and
    OpenAI families (`gpt-4o*`, `gpt-4.1*`, `gpt-5*`, `o1*`, `o3*`, `o4*`), else `max_tokens`;
    matches `AIAgent._max_tokens_param`.
- Never raises request middleware.
- With `clamp_existing: true`, lowers any existing cap (top-level, `inferenceConfig.maxTokens`, or
  `extra_body` caps) above the ceiling, and never raises a lower one.
- Skips the virtual `moa` provider (MoA fans out into auxiliary calls).

`llm_execution` (per-turn budget):

- Requires a `turn_id`. Tracks provider-reported output tokens (`completion_tokens` /
  `output_tokens`) per `(session_id, turn_id)` in memory, bounded to 512 turns; when a response
  carries no usage, estimates from the reply text at four characters per token.
- Caps each call to `min(ceiling, remaining budget)` (tightening an existing higher cap).
- Once the budget is used, answers later calls in that turn with a finished assistant reply in the
  shape of the session's API (`chat_completions`, `anthropic_messages`, `codex_responses`, and the
  chat shape other modes read) and never calls the provider.
- A provider exception propagates normally and is not counted against the budget.

## What it cannot do

- **It does not abort a stream mid-flight.** Plugin stream hooks are async observers and
  `llm_execution` only sees the finished response. The bound is enforced by the provider stopping at
  `max_tokens` / `max_completion_tokens` / `max_output_tokens` / `inferenceConfig.maxTokens`.
- **It does not cover auxiliary calls.** Titles, compression, vision and MoA reference calls do not
  pass through these middleware chains.
- **`clamp_existing: true` affects truncation recovery.** Hermes retries a truncated tool call (and
  a Codex incomplete response) with a boosted output cap. Clamping that boost back to the ceiling
  re-sends the same budget, so the retry may truncate again and burn the ceiling several times
  before Hermes gives up. Leave `clamp_existing` off unless you accept that trade.
- **Text continuation is still bounded per call, not per turn, unless `turn_output_budget` is set.**
  On `finish_reason=length`, Hermes may ask for up to 4 continuations; each is capped at the ceiling.
- **Per-turn tallies are in-memory and per-process.** A gateway restart or a second process does not
  share them. Use `turn_output_budget` as a guardrail, not an accounting ledger.
- **No dollar ceiling.** It counts output tokens only. For local cost estimates and a pre-call
  allowance, use `spend-reserve` from `NousResearch/hermes-labs-plugins`.

## Tests

The suite loads the plugin through Hermes' real plugin discovery in a temporary `HERMES_HOME` and
runs through `apply_llm_request_middleware` / `run_llm_execution_middleware`:

```bash
HERMES_AGENT_REPO=/path/to/hermes-agent PYTHONPATH=/path/to/hermes-agent python -m pytest -q
```

## License

MIT. See [LICENSE](LICENSE).
