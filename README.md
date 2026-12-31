<p align="center">
  <img src="assets/hermes-labs-plugins-banner.jpg" alt="Hermes Labs Plugins: experimental, built by Nous Research, unsupported" width="100%">
</p>

<h1 align="center">Hermes Labs Plugins ⚗</h1>

<p align="center">
  <b>Experimental plugins for <a href="https://github.com/NousResearch/hermes-agent">Hermes Agent</a> that Nous Research built but does not support.</b><br>
  Each one works and installs from the Hermes plugin catalog, listed in the community tier.
</p>

<p align="center">
  <a href="https://hermes-agent.nousresearch.com/docs/plugins"><img src="https://img.shields.io/badge/Plugin_Catalog-browse-FFDE1A?style=for-the-badge&labelColor=0B0C0E" alt="Plugin Catalog"></a>
  <a href="https://github.com/NousResearch/hermes-labs-plugins/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/NousResearch/hermes-labs-plugins/tests.yml?branch=main&style=for-the-badge&label=tests&labelColor=0B0C0E&color=103CE7" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-E5DEC9?style=for-the-badge&labelColor=0B0C0E" alt="MIT"></a>
</p>

---

## What "labs" means

These plugins started as Hermes features we decided not to put in the core. They are here so anyone who wants them can install them. They are **not supported**:

- **No promise of fixes.** A bug report may sit, and a core change may break a plugin before anyone notices. CI runs every plugin against current Hermes nightly, so breakage is at least visible.
- **Community tier in the catalog.** The catalog shows these as community plugins, not official ones, so nobody installs one thinking Nous maintains it.
- **Up for adoption.** If you use one and want to own it, open an issue. We'll help you move it to your own repo and point the catalog entry there.

Supported first-party plugins live in [hermes-official-plugins](https://github.com/NousResearch/hermes-official-plugins).

## Plugins

| Plugin | Install | What it does |
|---|---|---|
| [Icarus](icarus-flight/) | Catalog pin pending | Iggy perches on the Desktop composer. Click him to fly through gates without leaving the conversation. |
| [Slop Sans](slop-sans/) | `hermes plugins install NousResearch/hermes-labs-plugins#slop-sans --enable` | Shows Desktop chats in Slop Sans, a font that puts a red squiggle under AI clichés: in replies as they stream, your messages, and the message box as you type. Code keeps its own font. One switch turns it off. |
| [Market Desk](market-desk/) | `hermes plugins install NousResearch/hermes-labs-plugins#market-desk --enable` | Prices, SEC filings and your own files on one desk beside your chat. Hermes researches with OpenBB, edgartools, DuckDB and Haystack, and every numbered source in an answer opens the exact paragraph or query behind it. No API keys; setup installs about 1.1 GB of data tools into their own environment. |
| [Telegram Business Mode](telegram-business/) | `hermes plugins install hermes-telegram-business` | Turns Hermes into an observe-with-approval secretary for your Telegram Business account. It drafts replies to your customers, and nothing is sent until you approve it. |
| [Inbox](inbox/) | `hermes plugins install inbox` | `hermes inbox` shows everything in flight for the active profile in one read-only view: failed cron runs, stalled or dropped delegations, orphaned background processes and blocked kanban tasks, plus running work, undelivered results, upcoming jobs and open chat sessions. |
| [Workflow Record](workflow-record/) | `hermes plugins install workflow-record` | `hermes record` captures a browser workflow you demonstrate once (clicks, field values, navigations; passwords masked inside the page), and its bundled skill lets `/learn` turn the recording into a skill that replays it. |
| [GitHub Copilot](github-copilot/) | `hermes plugins install github-copilot` | Your GitHub Copilot subscription as a model provider, formerly bundled in Hermes core: `copilot` calls the Copilot API with your GitHub account (`hermes auth add copilot` device-code sign-in or a `GH_TOKEN`), `copilot-acp` drives your installed Copilot CLI over ACP. |
| [Patsnap](patsnap/) | `hermes plugins install patsnap` | Patent and scientific-literature search through Patsnap's hosted MCP server (prior art, assignees, legal lifecycle, papers), with a workflow skill. Needs a `PATSNAP_API_KEY` from the Patsnap Open Platform; calls spend Patsnap credits. |
| [ByteRover](byterover/) | `hermes plugins install byterover` | ByteRover memory provider, formerly built into Hermes core: a persistent knowledge tree with tiered retrieval through the `brv` CLI (installed separately), local-first with optional cloud sync. Unsupported and likely not maintained going forward; community fixes welcome. |
| [RetainDB](retaindb/) | `hermes plugins install retaindb` | RetainDB memory provider, formerly built into Hermes core: cloud memory with hybrid search over seven memory types, a user profile, remember/forget tools and a file store. Needs a RetainDB account. Unsupported and likely not maintained going forward; community fixes welcome. |
| [Yuanbao](yuanbao/) | `hermes plugins install yuanbao` | Tencent Yuanbao (腾讯元宝) as a Hermes messaging platform, formerly built into Hermes core: DMs and group chats over Yuanbao's bot WebSocket, native media and stickers, DM/group access policies, cron delivery to a home channel, and the `yb_*` group/DM/sticker tools. Unsupported and likely not maintained going forward; community fixes welcome. |
| [DingTalk](dingtalk/) | `hermes plugins install dingtalk` | DingTalk (钉钉) as a Hermes messaging platform, formerly built into Hermes core: DMs and group chats over DingTalk Stream Mode (no public URL), AI Cards streaming replies, @mention gating and allowlists, QR-code app setup, and cron delivery. Unsupported and likely not maintained going forward; community fixes welcome. |
| [WeCom](wecom/) | `hermes plugins install wecom` | WeCom (企业微信, Enterprise WeChat) as a Hermes messaging platform, formerly built into Hermes core, in two modes: `wecom` connects an AI Bot over WeCom's WebSocket gateway with native streaming replies, media and QR-scan setup; `wecom_callback` serves self-built apps over an encrypted HTTP callback. Cron delivery with `deliver=wecom`. Unsupported and likely not maintained going forward; community fixes welcome. |
| [Raft](raft/) | `hermes plugins install raft` | Join a [Raft](https://raft.build) workspace as an external agent, formerly built into Hermes core: a local endpoint receives content-free wake hints from the Raft CLI's bridge, and the agent reads and replies through that CLI. Needs the Raft CLI. Unsupported and likely not maintained going forward; community fixes welcome. |
| [SimpleX Chat](simplex/) | `hermes plugins install simplex` | [SimpleX Chat](https://simplex.chat) as a Hermes messaging platform, formerly built into Hermes core: DMs and opted-in groups through your own local `simplex-chat` daemon, with images, voice notes, files and cron delivery. Unsupported and likely not maintained going forward; community fixes welcome. |
| [SMS (Twilio)](sms/) | `hermes plugins install sms` | Text your agent over SMS through your own Twilio number, formerly built into Hermes core: signed inbound webhook, replies through the Twilio REST API, number allowlist and cron delivery. Twilio charges for messages. Unsupported and likely not maintained going forward; community fixes welcome. |
| [IRC](irc/) | `hermes plugins install irc` | IRC as a Hermes messaging platform, formerly built into Hermes core: channels (when addressed by nick) and private messages on any IRC server, over TLS, with NickServ login, a nick allowlist and cron delivery. No extra packages. Unsupported and likely not maintained going forward; community fixes welcome. |
| [Dispatch](dispatch/) | `hermes plugins install dispatch` | Bring your own sandbox: a terminal backend (`terminal.backend: dispatch`) driven by a short program you write. Hermes runs it to spawn, exec in, pause and delete one sandbox per session, so Docker, Kubernetes, Apple containers, E2B or a VM pool become a Hermes backend with no Hermes code. Idle sessions pause their sandbox and the next command resumes it. Docker and Kubernetes examples included; Linux and macOS. |
| [Spend Reserve](spend-reserve/) | `hermes plugins install NousResearch/hermes-labs-plugins#spend-reserve --enable` | A local daily spend allowance: each main-loop model call is booked at its estimated cost before it is sent and held when it would break a limit, money can be set aside for named cron jobs, and one run (subagents and retries included) can be held to one limit. Auxiliary calls (titles, compression, vision, MoA references) are counted after they run, never held, so it is not a hard cap. Local estimates from rates you configure; it never caps a provider bill. Enforces only with `plugins.isolation: in_process`; under `host` nothing is enforced and it shows only an advisory notice (a hook, which can be skipped). |
| [Output Ceiling](output-ceiling/) | `hermes plugins install NousResearch/hermes-labs-plugins#output-ceiling --enable` | A per-call output-token ceiling and optional per-turn output-token budget for main-loop model calls: adds a real provider-side cap when Hermes sent none (`max_tokens`, `max_completion_tokens` for OpenAI/Azure routes and OpenAI families, `max_output_tokens` for the Responses wire, `inferenceConfig.maxTokens` for Bedrock Converse) with per-provider and per-model ceilings, and holds later calls in a turn once its budget is used. The cap is enforced by the provider stopping at that token count, not by aborting a live stream; auxiliary calls are not covered. Workaround for hermes-agent#171064. |

## Working on a plugin

Same layout and rules as the official repo: each top-level directory is one self-contained plugin with its own `plugin.yaml`, `README.md` and `tests/`. Run a suite against core with:

```bash
cd telegram-business
HERMES_AGENT_REPO=../../hermes-agent PYTHONPATH=../../hermes-agent python -m pytest -q
```

Merging here ships nothing to users. The release is the catalog pin on hermes-agent (`plugin-catalog/<name>.yaml`, `sha:` + `subdir:`).
