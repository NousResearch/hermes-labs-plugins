# Slop Sans for Hermes

> **Hermes Labs: experimental and unsupported.** Built by Nous Research, open to community adoption. [What Labs means](../README.md#what-labs-means).

A Hermes Desktop plugin that shows your chats in [Slop Sans](https://github.com/context-dot-dev/slopsans), a font that puts a red squiggle under AI clichés. It covers replies as they stream in, your own messages, and the message box as you type.

![The same chat with the plugin off and on. With it on, "In today's fast-paced world", "game changer" and "Let that sink in" get red squiggles; code and plain sentences don't.](docs/before-after.png)

## Install

```bash
hermes plugins install NousResearch/hermes-labs-plugins#slop-sans --enable
```

If chats don't change in Hermes Desktop, find **Slop Sans** among your plugins and turn on its Desktop switch.

## Turn it on and off

- **Settings → Plugins → Slop Sans** has the switch.
- Or open the command palette (Ctrl+K, or Cmd+K on a Mac) and run **Slop Sans: turn on or off**.
- To use a shortcut, set one for **Turn Slop Sans on or off** in **Settings → Keyboard Shortcuts**.

It changes right away and remembers your choice.

## What to expect

- **A squiggle doesn't prove AI wrote something.** The font matches a list of stock phrases, and people use those too.
- **A phrase that wraps onto the next line** may be only partly marked.
- **Code keeps its own font,** and so does the rest of the app.
- **Desktop only.** In a terminal, the terminal picks the font, so the command-line version of Hermes isn't affected.
- It makes no network requests and doesn't change what is sent to the model.

## Working on it

Edit `src/plugin.js`, then run `python3 build.py`. That writes `desktop/plugin.js`, the file Hermes loads, with the fonts embedded; `python -m pytest -q` checks that it's up to date. `tools/make_styles.py` builds the files in `fonts/`: Slop Sans only comes in Regular, so bold and italic combine letter shapes from Inter 4.1 with Slop Sans's phrase rules. It also adjusts one rule so that typing in long paragraphs stays fast.

The plugin styles Hermes' chat area through its page markup, so a future Hermes redesign could need an update here.

## Credits and licences

- [Slop Sans](https://github.com/context-dot-dev/slopsans) is by [Context.dev](https://www.context.dev), built with [DualDet-v3-9B](https://huggingface.co/ecogpt/dualdet-v3-9b) by [EcoGPT](https://ecogpt.com). This plugin is a separate project.
- Letter shapes come from [Inter](https://github.com/rsms/inter).
- The code is under the [MIT licence](LICENSE). The fonts keep their own: [SIL Open Font License](fonts/OFL.txt), [EcoGPT attribution licence](fonts/EcoGPT-LICENSE.txt), [third-party notices](fonts/ThirdPartyNotices.txt).
