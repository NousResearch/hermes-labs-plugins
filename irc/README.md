# IRC

> **Labs plugin: works, but unsupported.** IRC is now a Hermes Labs plugin: built by Nous Research, not supported, and likely not maintained going forward. Fixes from the community are welcome. See [what "labs" means](../README.md#what-labs-means).

Part of [Hermes Labs Plugins](../README.md). Formerly built into
[hermes-agent](https://github.com/NousResearch/hermes-agent) core (`plugins/platforms/irc`); this directory
carries its full history.

The IRC adapter connects Hermes to any IRC server and relays messages between an IRC channel (or direct messages) and the agent. It speaks the IRC protocol over Python's stdlib `asyncio` — **no external dependencies, no SDK, no daemon**. It works with your own IRC server (for example [Ergo](https://github.com/ergochat/ergo)) and with networks that permit AI clients.

> **Not on Libera.Chat.** [Its bot policy](https://libera.chat/news/bot-policy-update) effectively bans AI assistants and agents. Hermes warns when you set it up or connect there; it does not block you.

IRC is plain text: there is no voice, image, file, thread, reaction, typing, or streaming support — replies are sent as `PRIVMSG` lines, with long messages split to fit the IRC line limit.

Everything an existing setup relies on is unchanged: platform name `irc`, the `IRC_*` environment variables, the `platforms.irc` config keys and `IRC_HOME_CHANNEL`.

## Install

```bash
hermes plugins install irc --enable
```

Then set the variables below in the profile's `.env`. A running gateway picks the plugin up; restart it if it says so.

On an older Hermes that still ships IRC built in, the plugin stays inactive and logs one line: the built-in keeps
working.

## Prerequisites

- An IRC server to connect to (e.g. `irc.example.org`)
- A channel to join (e.g. `#hermes`) — comma-separate to join several
- A nickname for the bot (default: `hermes-bot`)
- Optional: a registered nick + NickServ password if your network requires identification

## Configure Hermes

With the plugin installed and enabled, run `hermes gateway setup` and pick **IRC** for a guided walk-through.

You can also configure IRC two ways — environment variables (for a quick env-only setup) or the `gateway` block in `~/.hermes/config.yaml`.

### Option A — config.yaml

```yaml
gateway:
  platforms:
    irc:
      enabled: true
      extra:
        server: irc.example.org
        port: 6697
        nickname: hermes-bot
        channel: "#hermes"
        use_tls: true
        server_password: ""       # optional server password
        nickserv_password: ""     # optional NickServ identification
        sasl_username: ""         # optional SASL account, defaults to the nickname
        sasl_password: ""         # optional SASL PLAIN login before registration
        allowed_users: []         # nicks that may talk to the bot; empty = nobody (see Access control)
        max_message_length: 450   # IRC line limit (safe default)
        enable_channel_logging: false      # opt-in passive SQLite logging (default: false)
        channel_log_db_path: ""            # optional override; default {HERMES_HOME}/state/irc_channel_logs.db
        channel_log_retention_days: 14     # days kept before pruning; <= 0 keeps forever
```

### Option B — environment variables

| Variable | Required | Description |
|----------|:--------:|-------------|
| `IRC_SERVER` | ✅ | IRC server hostname (e.g. `irc.example.org`) |
| `IRC_CHANNEL` | ✅ | Channel(s) to join — comma-separate for multiple |
| `IRC_NICKNAME` | ✅ | Bot nickname (default: `hermes-bot`) |
| `IRC_PORT` | — | Server port (default: `6697` with TLS, `6667` without) |
| `IRC_USE_TLS` | — | Use TLS (default `true`, port 6697). Only `false`, `no`, `off` or `0` turns it off; any other text keeps TLS on and is named in the log |
| `IRC_SERVER_PASSWORD` | — | Server password for the `PASS` command |
| `IRC_NICKSERV_PASSWORD` | — | NickServ password for automatic IDENTIFY on connect |
| `IRC_SASL_USERNAME` | — | Account for SASL PLAIN login (default: the nickname) |
| `IRC_SASL_PASSWORD` | — | Password for SASL PLAIN login on connect |
| `IRC_ALLOWED_USERS` | — | Comma-separated nicks allowed to talk to the bot |
| `IRC_ALLOW_ALL_USERS` | — | Allow anyone in the channel to talk to the bot (dev only) |
| `IRC_HOME_CHANNEL` | — | Channel for cron / notification delivery (defaults to `IRC_CHANNEL`) |
| `IRC_ENABLE_CHANNEL_LOGGING` | — | Opt-in passive SQLite logging of incoming IRC `PRIVMSG`s (default `false`; only `1`/`true`/`yes`/`on` enables it). Records third-party channel messages, DMs, and `user@host` |
| `IRC_CHANNEL_LOG_DB_PATH` | — | Override SQLite database path (default `{HERMES_HOME}/state/irc_channel_logs.db`) |
| `IRC_CHANNEL_LOG_RETENTION_DAYS` | — | Retention window in days (default `14`; `0` or negative keeps history forever) |

## Access control

By default, only nicks listed in `allowed_users` (or `IRC_ALLOWED_USERS`) may talk to the bot. Leave the list empty **and** set `IRC_ALLOW_ALL_USERS=true` to let anyone in the channel chat with Hermes — useful for testing, but not recommended on public networks since IRC nicks are not authenticated unless the network enforces NickServ.

The same applies to the lists. `allowed_users` and [`approvals.approvers`](https://hermes-agent.nousresearch.com/docs/user-guide/security#who-can-answer-an-approval-in-a-shared-chat-approvalsapprovers) compare the sender's nick and nothing else: not the user, the host or a services account. A listed nick identifies a person only on a network that enforces nick registration. On a network that does not, anyone can use a listed nick while its owner is offline, and Hermes treats them as that person. There, limit who can connect to the server, for example with a server password; an invite-only channel is not enough, because the bot also answers private messages.

The admin lists `allow_admin_from` (private messages) and `group_allow_admin_from` (channels) have the same limit, and more depends on them: a sender with a listed admin nick can run every [slash command](https://hermes-agent.nousresearch.com/docs/reference/slash-commands#permissions-and-adminuser-split) and answer approvals, even when `approvals.approvers` is narrowed. Write nicks in the admin lists and in `approvals.approvers` with the exact capitalization the person uses; unlike `allowed_users`, these lists are case-sensitive.

If your network registers nicks, set `IRC_NICKSERV_PASSWORD` (or `nickserv_password`) so the bot identifies to NickServ on connect and keeps its registered nick.

If your network requires SASL, as some do for certain address ranges and Ergo does with `require-sasl`, set `IRC_SASL_PASSWORD` (or `sasl_password`) instead. The bot then logs in before registration completes, which NickServ IDENTIFY cannot do. `IRC_SASL_USERNAME` defaults to the nickname, and the `-cron` connection used for out-of-process delivery logs in to the same account. Keep TLS on: SASL PLAIN sends the password itself.

## Channels vs. DMs

- Messages in a joined channel are treated as a **group** conversation.
- Private messages to the bot are treated as **direct messages**.

Cron jobs and notifications are delivered to the **home channel** — `IRC_HOME_CHANNEL` if set, otherwise the first `IRC_CHANNEL`.

## Passive channel logging (opt-in)

By default, passive channel logging is **off**: Hermes creates no database file, runs no background logger, and registers no log query tools.

When you explicitly enable it (`IRC_ENABLE_CHANNEL_LOGGING=true` in the profile's `.env`, or `enable_channel_logging: true` under `platforms.irc.extra` in `config.yaml`; env overrides YAML), the IRC adapter records incoming `PRIVMSG` lines ahead of the nick-addressing and `allowed_users` gates with zero agent turns and zero LLM cost. Addressing, authorization, and message dispatch stay unchanged. Writes run off the receive loop through a bounded stdlib `sqlite3` (WAL + FTS5) worker flushed on disconnect, with opportunistic hourly retention pruning when `channel_log_retention_days > 0`.

Enabling channel logging registers two read-only agent tools in the `irc_logs` toolset:

- `search_irc_logs(query, channel?, nick?, hours?, limit?)` — FTS5 keyword/phrase search (with automatic `LIKE` fallback) across logged scrollback.
- `get_channel_history(channel, nick?, hours?, limit?)` — chronological scrollback for a channel (e.g. `#help`) or DM nick.

> **Privacy notice.** When enabled, passive channel logging stores third-party channel chatter (including messages not addressed to the bot and messages from users outside `allowed_users`), direct messages to the bot (filed under the sender's nick), and each sender's `user@host` in a local SQLite database created with owner-only `0600` permissions on POSIX systems. Check your channel and network policies before enabling it.

> **Untrusted input.** Logged IRC messages are third-party text from arbitrary users in the channel, including users not authorized to instruct the bot. Both query tools sanitize headers, flatten control characters/newlines, neutralize embedded delimiter tokens, and wrap all rendered output (including empty results) inside `<untrusted_tool_result>` boundaries so logged messages are treated as data rather than instructions.

## Run the gateway

```bash
hermes gateway start
```

Check status with `hermes gateway status` — IRC connection state is reported there, including for env-only setups.

If the server refuses the login (wrong server password, host not accepted, or a ban), the status shows that reason and Hermes stops retrying: fix the cause, then restart the gateway. A server password that worked since the gateway started and is then refused is retried, after 30 seconds at first and at most every 5 minutes, because servers also refuse it while they restart. A refused nickname is shown there too. It is retried, because some servers hold a nickname only for a while, and so is a connection that is only dropped or throttled. A connection that dies without closing (a router that forgets it, a Wi-Fi or VPN switch, sleep) is noticed within about three minutes and reconnected; messages sent to the bot in between are lost, because IRC does not store them.

## Notes

- Long agent replies are automatically split into multiple `PRIVMSG` lines to stay within the IRC line limit (`max_message_length`, default 450 bytes after protocol overhead).
- If the server refuses a channel (invite-only, banned, full), the gateway log names it. The bot stays connected for private messages and its other channels.
- The adapter acquires a scoped credential lock per server+nick, so two Hermes agents won't fight over the same IRC identity.
