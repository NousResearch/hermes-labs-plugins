# spend-reserve (Labs)

A local daily spend allowance for Hermes, with money set aside for named scheduled jobs and an optional limit per run. **Unsupported Labs plugin, off until you enable it.**

Before each main-loop model call goes out, spend-reserve books the call's estimated cost against your limits. If the call would break a limit, it never reaches the provider: the turn ends with a short reply saying why. When a call returns, its booking becomes the cost from the provider's reported usage. A failed or stopped call gives its booking back.

All amounts are **local estimates** from rates you configure. spend-reserve never reserves capacity at a provider and never caps a provider bill.

## What it covers, and what it does not

| Call | What happens |
|---|---|
| Main-loop calls (chat, gateway, `hermes chat -q`, cron, subagents, plugin session forks) | Booked before they are sent. **Held** when they would break a limit: 0 requests reach the provider, no retry, no fallback. |
| Auxiliary calls (titles, compression, vision, MoA reference/aggregator calls, cache keep-alives) | **Counted after they run**, at their reported usage. They are **never held**: current Hermes gives plugins no point to stop them before they are sent. Their spend still counts toward every limit, so the next main-loop call is checked against it. |
| An auxiliary call that reports no usage, or whose model has no rate | Not counted; `status` shows how many. |
| A MoA turn | Its main-loop request is admitted at zero cost (held only once a limit is already used up); its physical reference/aggregator calls are counted as auxiliary. |

## Install

```bash
hermes plugins install NousResearch/hermes-labs-plugins#spend-reserve --enable
```

## Settings

Under `plugins.entries.spend-reserve.settings` in `config.yaml` (every limit is optional):

```yaml
plugins:
  entries:
    spend-reserve:
      settings:
        daily_usd: 5.00          # today's allowance for this profile (local day)
        per_task_usd: 1.00       # one top-level session or cron run, subagents and retries included
        reserves:                # set aside for named cron jobs (job name or id)
          morning brief: 1.50
        prices:                  # USD per million tokens; both fields required (0 if free)
          anthropic/claude-sonnet-5: {input: 3.0, output: 15.0}
        allow_unpriced: false    # true lets calls on models with no rate through
        default_output_tokens: 4096  # output assumed when a request sets no max tokens
```

- **Reserves.** Money set aside for a named cron job stays out of reach of ad hoc chats and other jobs. A call for that job, or from a subagent it started, draws on the job's reserve.
- **Per-run limit.** Counts a whole delegation tree: the parent session, its subagents at any depth (recorded through the `subagent_start` hook), and every retry. A retry never resets the limit.
- **Unpriced models.** While any limit is set, a main-loop call on a model with no rate under `prices` is held for review (`allow_unpriced: true` lets it through). A rate is looked up by the exact model name, then by the part after the last `/`.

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

When the provider itself answers out of quota (HTTP 429), the booking is released and the job's line says *held by the provider: out of quota. Local reserve kept; provider capacity is not guaranteed.*

## How it works

- `llm_execution` middleware books, calls and settles each main-loop request. A held call is replaced by a finished assistant reply in the session's API shape (chat completions, Anthropic Messages, Responses), which the middleware guide documents as a supported way to replace the provider call.
- The ledger is one SQLite file per profile (`plugin-data/spend-reserve/ledger.db`), shared by the CLI, the gateway and cron. The check and the booking happen in one `BEGIN IMMEDIATE` transaction, so two callers (threads or processes) cannot both take the last of an allowance.
- A booking stays held for as long as the process that made it is running: each process holds an OS lock under `plugin-data/spend-reserve/owners/`. Only bookings whose process exited without settling are given back.
- `post_auxiliary_call` counts finished auxiliary calls; `subagent_start` records which session each subagent works for. A cron run's top-level session is bound to its run when it first books, so its subagents draw on the job's reserve even though cron identity is hidden from delegated children.

spend-reserve sends nothing anywhere: no telemetry, no network calls of its own.

## Origin

Ported from [NousResearch/hermes-agent#169744](https://github.com/NousResearch/hermes-agent/pull/169744), which added the plugin to core together with three new core seams (`LocalReply`, an `auxiliary_execution` middleware kind and `ctx.initiating_session_id()`). This Labs version needs none of them and runs on Hermes 1.0.4 and later; the cost is that auxiliary calls are counted after they run instead of held.
