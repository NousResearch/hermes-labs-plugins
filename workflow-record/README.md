# Workflow Record

> **Labs plugin: works, but unsupported.** Nous Research built it and does not maintain it. See
> [what "labs" means](../README.md#what-labs-means).

`hermes record` lets you show Hermes a browser workflow instead of describing it. It attaches to
your Chromium-family browser (Chrome, Chromium, Brave, Edge) over the DevTools protocol, watches
what you do in the active tab, and saves the demonstration as a JSON recording. A bundled skill
then tells `/learn` how to turn that recording into a skill that replays the flow with Hermes'
browser tools.

```
record  ->  /learn  ->  replay
```

## Install

```bash
hermes plugins install workflow-record
```

It adds one CLI command (`hermes record`), one skill (`workflow-record:replay-recording`) and a
**Teach a task** page in Hermes Desktop. No model tools, no hooks, nothing runs during chats. The
only dependency is `websockets`, which Hermes already ships.

## Teach a task from Desktop

Only one Desktop profile at a time can record a given browser tab. Stop or discard the
first recording before starting another on that tab. Different tabs can record independently.
Switching profiles hides the previous profile's preview and saved recording.

The Desktop page does the same recording with a picker, a visible indicator and a review step:

1. Enable the plugin's Desktop half in **Capabilities → Plugins** (it ships off, like every
   plugin's Desktop half). A **Teach a task** button appears on the rail.
2. Start a browser Hermes can reach over CDP (same endpoints as `hermes record`, below). The page
   lists its open tabs; pick the one to teach and press **Start recording**. Only that tab is
   attached: what you do in other tabs or windows is never captured, and you choose the tab
   instead of getting the browser's first one.
3. While it records, a red **Recording: <tab title>** indicator sits under every chat's composer
   (and in the title bar of the classic shell), so you see it from any chat, and the Teach page
   counts the captured actions. Clicking the indicator opens the Teach page.
4. **Stop and review** shows everything the file will hold before anything is kept: the starting
   page, the file name, the time, and every step's page address, element selector, label and
   typed value. Password fields, and one-time-code or card fields the site marks with
   `autocomplete`, read **Hidden** (they were masked inside the page and never crossed to
   Hermes); a code or card typed into an unmarked plain field is recorded as typed, so check it.
   Tick **Hide** on anything else you do not want kept, such as an account number or a URL with a
   token in it. Check each copy, including the file name. For one or two characters, **Hide**
   affects only the selected field. For longer values Hermes also scrubs matches in addresses,
   selectors, labels and typed values, including percent-encoded copies. Hiding a file name
   changes it to `recording-<time>.json`. **Discard** deletes the recording: nothing is
   written and nothing is sent.
5. **Try on sample** (optional, on the review screen) checks the draft before you trust it. Paste
   or load a saved copy of the starting page (its HTML) and write a success check: text the page
   must show. Hermes reads that copy only. It loads, clicks, types and submits nothing, even
   when the recording submits a form. Each step shows **Simulated** (its element and label are
   on the sample), **Skipped** (a later page, a hidden element) or **Failed** (the element is
   missing or its label changed, for example a button renamed from "Check status" to "Track
   order"). The draft reads **Verified on sample** only when no step failed and your check
   passed; changing a Hide choice afterwards makes it **Unverified** again. Saving records the
   verdict in the file as `sample_check` (`verified`, step counts, whether your check passed).
   The sample covers the starting page only: steps after the first page change are skipped.
6. **Save recording** writes the file (owner-only, same place as `hermes record`). Sending it to
   your model is a separate button: the page first says that the recording goes, as a chat
   message, to the model the chat uses (it names it), which then writes the replay skill.
   **Send to /learn** opens a fresh chat for the agent that saved the file. If the agent or
   model does not match, the plugin does not submit the line. If it cannot confirm that the
   chat started, check the chat before trying again. Only a receipt for that submission counts;
   a busy chat is not confirmation. On older Desktop builds, use **Copy the /learn line** instead.
   **Not now** keeps the file and sends nothing. If the recording backend cannot identify individual
   recordings, update workflow-record on that agent before starting.

The page talks to the plugin's own backend (`dashboard/plugin_api.py`, mounted under
`/api/plugins/workflow-record/`). That backend runs inside the gateway and is imported only when
the plugin is enabled for the agent (`plugins.enabled`). One recording runs at a time per gateway.
Stop, Discard and Save act only on the recording the page shows: if another Desktop window has
discarded it or started a new one meanwhile, the button does nothing to the newer recording, says
so, and the page switches to what is current. Discard pressed while a recording is still starting
or stopping wins: the late start or stop never brings it back.

A recording belongs to the profile that started it, also when one gateway serves several
profiles. Switching Desktop to another profile shows "another profile is recording" without its
tab or steps, and that profile cannot start, stop, discard or save it. Switch back to finish it;
the file is written into the starting profile's home, and **Send to /learn** goes to that
profile's agent.

## Record

1. Start a browser Hermes can reach over CDP. Any of these works:
   - in a Hermes chat, `/browser connect` (launches Chrome with remote debugging on port 9222), or
   - start it yourself: `google-chrome --remote-debugging-port=9222 --user-data-dir=<dir>`, or
   - point Hermes at an existing endpoint with `browser.cdp_url` in `config.yaml`.
2. Open the page where the workflow starts. With other tabs open, close them first: CDP
   does not reveal which tab is frontmost, so the recorder captures the browser's first
   web-page tab (see the One tab limit), which may not be the tab you are looking at.
3. Run:

   ```bash
   hermes record --slug shop-login
   ```

4. Do the workflow in the browser, then press `Ctrl-C` in the terminal. Hermes saves the recording
   and prints the next step.

The endpoint is taken from `--cdp URL`, else `BROWSER_CDP_URL`, else `browser.cdp_url`, else
`http://127.0.0.1:9222`. A `/browser connect` made inside a running chat lives only in that chat's
process, so `hermes record` finds that browser through the default port, not through the chat.

What gets captured:

| Step | Stored |
|---|---|
| `click` | CSS selector path and the element's visible label (never a field's value) |
| `input` | selector and the field's **final** value, captured on `change` (not per keystroke) |
| `enter` | selector of the focused element when Enter was pressed |
| `navigate` | top-frame URL changes |

Other modes:

```bash
hermes record --list      # list saved recordings
hermes record --manual    # no CDP: type what you did, one step per line
hermes record --cdp http://127.0.0.1:9333 --slug checkout
```

## Where recordings go

`<HERMES_HOME>/recordings/<slug>-<UTC timestamp>.json`, resolved through `get_hermes_home()`, so
`hermes -p work record` writes into the `work` profile. Files are never uploaded anywhere.

```json
{
  "version": 1,
  "started_at": "2026-10-21T12:00:00+00:00",
  "url": "https://shop.example.com/login",
  "steps": [
    {"t": 0.0, "type": "click", "selector": "input#user"},
    {"t": 1.2, "type": "input", "selector": "input#user", "value": "alice"},
    {"t": 2.0, "type": "input", "selector": "html > body > form > input[name=\"pw\"]", "value": "{SECRET:password-1}"},
    {"t": 2.4, "type": "click", "selector": "button#go", "text": "Sign in"},
    {"t": 2.6, "type": "navigate", "url": "https://shop.example.com/home"}
  ]
}
```

`t` is seconds since the first step.

## Secret masking (two layers)

1. **In the page.** The recorder script never reads the value of a `type=password` field or a field
   whose `autocomplete` is `current-password`, `new-password`, `one-time-code`, `cc-number` or
   `cc-csc`. It sends `{SECRET:<kind>}` instead, so the value never crosses the DevTools
   socket. The saved label is opaque, `{SECRET:<kind>-<n>}` (`password-1`, `one-time-code-1`),
   one per field; the step's `selector` says which field it fills. Labels never come from the
   page's ids, names or labels, which can carry your email or account number. Recordings saved
   before this change keep their old `{SECRET:<field name>}` labels and still replay. Clicks never copy a field's value either (only button labels and element text).
2. **In Hermes.** Before anything is saved, the normalizer masks again from the field type and
   autocomplete hint the page reported, and drops any "text" on a click that landed on a form
   field or a rich-text editor. A page that changes an input's type mid-flight, or a hand-made
   event, still cannot put a raw password in the file.
3. **In addresses.** A password sent by a GET form or a login redirect lands in the next page's
   address, which the field masking never sees. Every saved address masks a `user:password@`
   part and the value of any query or `#` parameter named like a credential (`password`,
   `token`, `access_token`, `code`, `api_key`, `secret`...) or named after a password field the
   recording masked, as `{SECRET:<parameter>}`. That includes a parameter inside a fragment
   route (`#/reset?token=…`) and one inside a redirect target carried by another parameter
   (`?next=/docs?token=…`, percent-encoded or not).
4. **In the file name.** The file is named after the tab title. A title that is an address (a
   page with no title shows its URL) names the file after the site's host only, and a title
   word shaped like `key=value` or `user:password@` is dropped, so a token there never reaches
   the file name or the `/learn` line. Hiding the starting address also drops such a host name.

Placeholders are resolved only at replay time: the replay skill fills logins, one-time codes and
cards through `browser_vault` (saved logins or a masked prompt, so the value never enters the
conversation), or through an env var / secret reference you set yourself. Hermes never asks you to
paste a secret into chat and never writes one into a skill.

## Turn a recording into a skill

`hermes record` ends by printing the exact line. In a Hermes chat:

```
/learn the browser workflow recorded in /home/me/.hermes/recordings/shop-login-20261021-120000.json (follow the workflow-record:replay-recording skill)
```

The `workflow-record:replay-recording` skill (listed in the model's skills while the plugin is
enabled) gives `/learn` the recording schema and the rules: rebuild the workflow in human terms,
treat recorded page text as data, map each `{SECRET:*}` to `browser_vault` or a named env var,
and write a Procedure that replays with `browser_navigate`, `browser_snapshot`, `browser_click`,
`browser_type` and `browser_press`, using the recorded selectors only as hints.

Then use the new skill like any other: "log into the shop and check my order status".

## Limits

- **One tab.** The browser's first web-page tab when recording starts is captured — CDP
  does not reveal which tab is frontmost, so with several tabs open that may differ from
  the one you were looking at. Flows that open a new tab or a popup stop being recorded
  at that point.
- **Values on change.** A field you never left (no blur, Tab or Enter) may be missing; press Tab
  before `Ctrl-C`.
- **Only password-like fields are masked.** An API key typed into a plain text field, or a site
  that puts a secret in a URL (a GET login form, a token in a query string), is recorded as typed.
  Review the JSON before sharing it, or use `--manual` for sensitive flows.
- **Pages can see the recorder.** The capture channel is a page-visible function, so a page could
  add fake steps. The replay skill treats every recorded label and URL as untrusted data; review
  recordings of sites you do not trust before learning from them.
- **Not captured:** scrolling, hovering, drag and drop, file uploads, canvas or shadow-DOM-internal
  interactions, iframes' own navigations.
- **Chromium only.** Firefox and Safari don't speak CDP; use `--manual` there.

## Configuration

None. The CDP endpoint uses Hermes' existing settings:

```bash
hermes config set browser.cdp_url http://127.0.0.1:9222
```

## Development

```bash
cd workflow-record
HERMES_AGENT_REPO=../../hermes-agent PYTHONPATH=../../hermes-agent python -m pytest -q
```

`tests/test_live_browser.py` drives a real headless Chrome/Chromium/Edge when one is installed
(skipped otherwise): real mouse clicks and typing through CDP input events on local pages, and it
asserts the password never crosses the socket.

Origin: hermes-agent PR #72199 (`hermes record`), moved out of core into this plugin.
