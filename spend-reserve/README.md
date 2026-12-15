# spend-reserve (Labs)

A local daily spend allowance for Hermes, with money set aside for named scheduled jobs and an optional limit per run. **Unsupported Labs plugin, off until you enable it.**

Before each main-loop model call goes out, spend-reserve books the call's estimated cost against your limits. If the call would break a limit, it never reaches the provider: the turn ends with a short reply saying why. When a call returns, its booking becomes the cost from the provider's reported usage.

**This is not a hard cap.** All amounts are local estimates from rates you configure. Auxiliary calls (including a MoA turn's reference calls, which run before the turn's own request is checked) are counted only after they run, and calls that report no usage count at an estimate or not at all (details below). spend-reserve never reserves capacity at a provider and never caps a provider bill.

## Requirements

- Hermes 1.0.4 or later.
- **`plugins.isolation: in_process`** (the default). Under `plugins.isolation: host`, a held reply and the booking cannot cross the plugin-host boundary, so spend-reserve **refuses to load** there and **no limit is enforced**. It never changes your isolation setting. What you see under `host`:
  - `logs/agent.log` and `logs/errors.log`: `WARNING ... Failed to load plugin 'spend-reserve': spend-reserve needs plugins.isolation: in_process; under plugins.isolation: host it cannot book or hold model calls, so it did not load and NO spend limit is enforced.`
  - `hermes spend-reserve status` does not exist (`'spend-reserve' is not a hermes command`).
  - `hermes plugins list` still shows it as `enabled` (that column is the config setting, not whether it loaded), and `hermes plugins validate` reports it as able to run in the plugin host: Hermes has no manifest field for "in-process only", so neither can know. The refusal is the plugin checking `HERMES_PLUGIN_HOST_PROCESS`, which Hermes sets inside the host.

## What it covers, and what it does not

| Call | What happens |
|---|---|
| Main-loop calls (chat, gateway, `hermes chat -q`, cron, subagents) | Booked before they are sent. **Held** when they would break a limit: the request is not sent, no retry, no fallback. |
| Auxiliary calls (titles, compression, vision, cache keep-alives, MoA reference and aggregator calls) | **Counted after they run**, at their reported usage. **Never held**: current Hermes gives plugins no point to stop them before they are sent. Their spend counts toward every limit, so the next main-loop call is checked against it. |
| A MoA turn | Its reference calls run **before** the turn's own request reaches spend-reserve, so they run even when the allowance is already used up. The turn's own request is admitted at zero cost and is held once nothing is left; the aggregator call then does not run. |
| A call whose provider reports no usage, or usage that is not a token count (negative, infinite, not a number) | Main-loop: counts at its estimate (`basis=estimate`). Auxiliary: not counted; `status` shows how many. |
| A main-loop call that fails or is stopped (Ctrl+C) after it was sent | Its booking is released and counts **$0**, even if the provider billed part of it. |
| The ledger cannot be reached (another process holds its write lock for 15 s), or a setting cannot be read | The call is **held** with the reason; nothing is sent unbooked. An unreadable setting holds every main-loop call until it is fixed. |

**Streaming.** A streamed main-loop call settles once the stream ends, at the usage the provider reported in it, else at its estimate. A streamed auxiliary call reports no usage to plugins and is not counted.

**At the limit.** A call may bring the total up to the limit exactly ($0.10 + $0.10 with `daily_usd: 0.20` both run). Once nothing is left, every call is held, zero-cost ones included (a MoA turn's own request, an unpriced call let through by `allow_unpriced`).

## Install

```bash
hermes plugins install NousResearch/hermes-labs-plugins#spend-reserve --enable
```

## Settings

Under `plugins.entries.spend-reserve.settings` in `config.yaml`. Every limit is optional; with none set, calls are only recorded.

```yaml
plugins:
  entries:
    spend-reserve:
      settings:
        daily_usd: 5.00          # today's allowance for this profile (local day)
        per_task_usd: 1.00       # one top-level session or cron run, subagents and retries included
        reserves:                # set aside for named cron jobs (the job's name or id)
          morning brief: 1.50
        prices:                  # USD per million tokens; both fields required (0 if free)
          openrouter/my-model: {input: 3.0, output: 15.0}
        allow_unpriced: false    # true lets calls on models with no rate through
        default_output_tokens: 4096  # output assumed when a request sets no max tokens
```

- Amounts must be finite numbers of zero or more; `default_output_tokens` a positive whole number; `allow_unpriced` `true` or `false` (the quoted strings `"true"`/`"false"` read the same). Anything else is an unreadable setting (above).
- **Reserves.** Money set aside for a named cron job stays out of reach of ad hoc chats and other jobs. A call for that job, or from a subagent it started, draws on the job's reserve.
- **Per-run limit.** Counts a whole delegation tree: the parent session, its subagents at any depth (recorded through the `subagent_start` hook), and every retry. A retry never resets the limit.
- **Unpriced models.** While any limit is set, a main-loop call on a model with no rate under `prices` is held for review (`allow_unpriced: true` lets it through). A rate is looked up by the model name the request carries, then by the part after its last `/`.

## What a held call looks like

- **Chat, `hermes chat -q`, gateway:** the turn ends with the reason as the assistant's reply, for example `Held by spend-reserve: today's allowance is used up. Allowance $0.25 | spent $0.20 | in flight $0.00 | set aside $0.00 | this call ~$0.10 (local estimates, not a provider bill)`. `hermes chat -q` exits 0: the turn completed, with that reply.
- **A cron run's own call:** the reply starts with `[CRON_FAILURE]` on a line by itself, so cron records the run as failed (`hermes cron run` exits 1, `last_status: error`, the reason as `last_error`) instead of delivering the reason as the job's result.
- **A subagent's call:** the reason goes back to the parent as the subagent's result, unmarked.

## Status

```bash
hermes spend-reserve status         # today's totals, reserves, held calls
hermes spend-reserve status --json
```

```
Spend reserve (local estimates from your configured rates; not a provider bill)
2026-12-14  allowance $0.50 | spent $0.50 | in flight $0.00 | set aside $0.00 | free for ad hoc work $0.00
Reserved jobs (a reserve keeps local allowance; it does not reserve provider capacity):
  brief  reserve $0.30 | used $0.30 | kept $0.00
Held calls today:
  1 x ad hoc work held to protect a reserve
```

When the provider itself answers out of quota (HTTP 429), the booking is released and the job's line says *held by the provider: out of quota. Local reserve kept; provider capacity is not guaranteed.* With an unreadable setting, `status` prints which one and exits 1.

## How it works

- `llm_execution` middleware books, calls and settles each main-loop request. A held call is replaced by a finished assistant reply in the session's API shape (chat completions, Anthropic Messages, Responses), which the middleware guide documents as a supported way to replace the provider call.
- The ledger is one SQLite file per profile (`plugin-data/spend-reserve/ledger.db`), shared by the CLI, the gateway and cron. The check and the booking happen in one `BEGIN IMMEDIATE` transaction, so two callers (threads or processes) cannot both take the last of an allowance.
- A booking stays held for as long as the process that made it is running: each process holds an OS lock under `plugin-data/spend-reserve/owners/`. Only bookings whose process exited without settling are given back.
- `post_auxiliary_call` counts finished auxiliary calls; `subagent_start` records which session each subagent works for. A cron run's top-level session is bound to its run when it first books, so its subagents draw on the job's reserve even though cron identity is hidden from delegated children.

spend-reserve sends nothing anywhere: no telemetry, no network calls of its own.

## Origin

Ported from [NousResearch/hermes-agent#169744](https://github.com/NousResearch/hermes-agent/pull/169744), which added the plugin to core together with three new core seams (`LocalReply`, an `auxiliary_execution` middleware kind and `ctx.initiating_session_id()`). This Labs version needs none of them and runs on Hermes 1.0.4 and later; the cost is that auxiliary calls are counted after they run instead of held.
