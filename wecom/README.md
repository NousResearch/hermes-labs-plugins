<p align="center"><img src="../assets/wecom.jpg" alt="WeCom, a Hermes Labs plugin" width="100%"></p>

# WeCom (Enterprise WeChat) for Hermes Agent

> **Labs plugin: works, but unsupported.** WeCom is now a Hermes Labs plugin: built by Nous Research, not supported, and likely not maintained going forward. Fixes from the community are welcome. See [what "labs" means](../README.md#what-labs-means).

Part of [Hermes Labs Plugins](../README.md): built by Nous Research, **not supported**. Formerly built into
[hermes-agent](https://github.com/NousResearch/hermes-agent) core (`plugins/platforms/wecom`); this directory
carries its full history.

[Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin for
[WeCom](https://work.weixin.qq.com/) (企业微信, Enterprise WeChat). One plugin, two gateway platforms:

1. **`wecom`: AI Bot mode.** Hermes connects out to WeCom's `openws` WebSocket gateway with a bot ID
   and secret, so no public endpoint is needed. Replies stream natively (WeCom's `stream` message
   type gives a typing animation and cumulative updates), images, files, video and AMR voice send as
   native media, and long inbound messages split by the client are merged back together.
   `hermes gateway setup` can fetch the bot credentials by scanning a QR code in the WeCom app.
2. **`wecom_callback`: self-built app mode.** Hermes serves an HTTP callback endpoint
   (`/wecom/callback`, port `8645` by default) that WeCom POSTs encrypted XML to; it verifies and
   decrypts each message (AES, `EncodingAESKey`), acknowledges at once, and replies through the
   app's `message/send` API. Several apps can share one endpoint (`platforms.wecom_callback.extra.apps`).

This used to be built into Hermes core. It now ships as a standalone plugin with the same platform
names, env vars and config keys. **If you already used WeCom with Hermes, you don't need to change
anything:** homes that used WeCom get the plugin installed automatically on `hermes update` or the
first start after updating. New users install it themselves; it is not installed by default.

## Install

From the Hermes plugin catalog:

```bash
hermes plugins install wecom
```

Python dependencies: `aiohttp`, `httpx`, `defusedxml` (safe parsing of untrusted callback XML) and
`cryptography`, resolved under Hermes's own pins. It needs a Hermes Agent release of `0.23.2` or newer.

## Configuration

Run `hermes gateway setup` and pick WeCom, or set the variables below in your profile's `.env`.

### AI Bot (`wecom`)

| Variable | Required | Purpose |
|---|---|---|
| `WECOM_BOT_ID` | yes | Smart Robot bot ID |
| `WECOM_SECRET` | yes | Smart Robot secret |
| `WECOM_WEBSOCKET_URL` | no | Gateway URL (default `wss://openws.work.weixin.qq.com`) |
| `WECOM_HOME_CHANNEL` (+ `_NAME`) | no | Chat ID for cron `deliver=wecom` and notifications |
| `WECOM_ALLOWED_USERS` | no | Comma-separated user IDs allowed to talk to the bot |
| `WECOM_ALLOW_ALL_USERS` | no | `true` lets anyone talk to the bot |
| `WECOM_DM_POLICY` / `WECOM_GROUP_POLICY` | no | `open`, `allowlist`, `pairing` (default) or `disabled` |

The platform enables once both `WECOM_BOT_ID` and `WECOM_SECRET` are set.

**Groups are off until you allow them.** Pairing works only in direct messages, so with the default
`WECOM_GROUP_POLICY=pairing` the bot ignores every group message. The log then says `Group message DROPPED by
policy` with the group's chat ID. To use the bot in a group, list that chat ID in `config.yaml` (there is no
variable for the list):

```yaml
platforms:
  wecom:
    extra:
      group_policy: allowlist
      group_allow_from: [the-chat-id]
      # groups:                          # optional: only these people in that group
      #   the-chat-id:
      #     allow_from: [user-id-1]
```

| `group_policy` | Who gets an answer in a group |
|---|---|
| `pairing` (default), `disabled` | nobody |
| `allowlist` | everyone in the listed groups, unless `groups.<chat_id>.allow_from` names people. If you set `WECOM_ALLOWED_USERS`, add the people who write in the group to it as well |
| `open` | in any group, only people in `WECOM_ALLOWED_USERS` or approved by pairing |

WeCom allows one connection per bot, so run one gateway per bot. A second gateway on the same computer is
refused. If the bot is connected somewhere else, the gateway waits (10 seconds, then 1 and 5 minutes while
that goes on) and says so in the log. A `hermes send` in another process interrupts it for about 10 seconds.

### Self-built app (`wecom_callback`)

| Variable | Required | Purpose |
|---|---|---|
| `WECOM_CALLBACK_CORP_ID` | yes | Corp ID |
| `WECOM_CALLBACK_CORP_SECRET` | yes | App secret |
| `WECOM_CALLBACK_AGENT_ID` | yes | App agent ID |
| `WECOM_CALLBACK_TOKEN` | yes | Callback verification token |
| `WECOM_CALLBACK_ENCODING_AES_KEY` | yes | Callback EncodingAESKey |
| `WECOM_CALLBACK_HOST` | no | Bind address (default: all interfaces, IPv4 and IPv6) |
| `WECOM_CALLBACK_PORT` | no | Bind port (default `8645`) |
| `WECOM_CALLBACK_ALLOWED_USERS` / `WECOM_CALLBACK_ALLOW_ALL_USERS` | no | Who may talk to the app |

The platform enables once both the corp ID and corp secret are set; a profile without them never
binds the callback port. Point the app's **Receive messages** URL at
`https://<your-host>/wecom/callback`.

## Development

The tests import Hermes core, so run them with a hermes-agent checkout on `PYTHONPATH`:

```bash
cd wecom
PYTHONPATH=/path/to/hermes-agent python -m pytest -q
```

## License

MIT, see [LICENSE](LICENSE).
