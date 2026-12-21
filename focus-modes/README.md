# Focus Modes · a focus switch for Hermes Desktop

> **Hermes Labs: experimental and unsupported.** Built by Nous Research, open to community adoption. [What Labs means](../README.md#what-labs-means).

A focus mode is a named whitelist of **agents** (Hermes profiles and bots), **plugins**, and **machines**. While a mode is active, everything not in its whitelist is hidden from the sidebar, so you can switch between a work setup, a personal setup and everything-at-once without moving account or profile settings.

**No mode** is a first-class state and shows everything. Selecting a mode never disables a plugin, stops an agent or closes an open page; it only hides launchers and lists.

## What a mode controls

- Bot Mode roster rows for unselected agents, and profile-rail squares for unselected agents.
- Redesigned ("new experience" / portal) sidebar agent cards for unselected profiles, including the chats nested beneath them.
- Machine groups: a machine disappears when all of its profiles are filtered out, and each mode also has a **Machines** checklist. Unchecking a machine hides its machine group even when one of its profiles is selected; all checked means no machine restriction. Existing modes start unrestricted (`machines: null`).
- Sidebar entries contributed by unselected plugins.
- The always-available switch at the right end of the status bar. The management page is at `/focus-modes`, also reachable from the Focus sidebar row, the command palette and the switch menu.

## Data and permissions

The plugin runs in the Desktop renderer. It reads the configured Desktop gateway roster (`host.agents()` and `host.profiles.list()`), plugin decisions and rendered sidebar markup, and writes its mode settings to local plugin storage. It observes DOM mutations to keep filtered rows hidden as the sidebar re-renders.

It makes **no direct third-party network requests**; the SDK roster calls enumerate configured gateways through Desktop. It uses **no credentials, telemetry or shell commands**, starts **no background processes**, and ships **no agent tools or Python runtime**. Filtering is presentation-only and relies on stable Desktop markup (`data-roster-key`, `data-slot="profile-rail"`, `data-slot="agent-group"`, `data-slot="gateway-group"` and sidebar nav hooks); a Desktop layout change can break those selectors.

## Install

This is a Desktop-only Labs plugin, not yet a catalog listing. Copy the bundle to the **client** machine running the Desktop app (not a remote gateway):

```
$HERMES_HOME/desktop-plugins/focus-modes/plugin.js
```

`$HERMES_HOME` defaults to `~/.hermes`. Desktop watches that directory and loads or hot-reloads the plugin. If it does not appear, run **Reload desktop plugins** from the command palette. Remove the directory and reload to uninstall.

After reload, open **Focus modes** from the sidebar or command palette, create a mode, tick the agents, machines and plugins that belong to it, then choose the mode from the status-bar switch. Choose **No mode** to show everything again.

## Limits

- Visibility is presentation-only. A mode never disables a plugin or stops an agent; it only hides launchers/lists. A plugin page already open (or opened by URL/palette) is not force-closed.
- Plugin discovery reads sidebar entries currently rendered plus the plugin-decisions map; a plugin with no sidebar entry can be added by id in the editor.
- Agent filtering covers the Bot Mode roster, the profile rail and the redesigned portal sidebar's `data-slot="agent-group"` cards. The classic Sessions list is not filtered per profile.
- Portal plugin rail rows currently have no stable plugin id attribute; plugin filtering there needs a follow-up hook.
- Portal cards and machine headings are matched by accessible labels. Gateways that share one display label cannot be told apart because the portal does not expose their connection ids; an explicit Machines whitelist shows such a group only when every gateway with that label is selected, and identically labelled cards in an ambiguous group stay visible only when every matching profile on those gateways is selected.
- Profile-rail squares are matched by their accessible label, so a profile whose display name changes needs the page/rail refresh (the editor refreshes agents on open).

## Development

`desktop/plugin.js` is the whole plugin: plain ESM, no build step. With Node installed:

```bash
node --check desktop/plugin.js
node tests/harness.mjs desktop/plugin.js tests/plugin.test.mjs
```

`tests/harness.mjs` stubs the Desktop plugin SDK and React, imports the real bundle, and runs the headless suite. `tests/mutants.tsv` lists mutation checks for the pure logic tests. `python -m pytest -q tests` runs the package checks used by CI.
