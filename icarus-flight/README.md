# Icarus · Iggy takes flight

> **Hermes Labs: experimental and unsupported.** Built by Nous Research, open to community adoption. [What Labs means](../README.md#what-labs-means).

Iggy is a little bird in a winged helmet, perched above the message box. He walks, swings his feet, chases a golden olive and sometimes nods off. Drag him into the conversation and release him to watch him fly home. Hover to wake him from a nap.

Click him or choose **Play Icarus** in the command palette. Tap or press Space to flap through the gates. Three cleared gates trigger Solar Rush, which flies the next three for you. Its cooldown counts active play, including retries. Press P to pause or Escape to leave. At game over, choose **Replay** to start another run. Tap anywhere else to return to the draft.

Choose **Icarus: Work mode**, **Playful mode** or **Pause companion** in the palette. Spontaneous flights are at least a minute apart. The companion is silent. The game has its own mute control. Reduced Motion keeps Iggy still and skips the launch and crash animations.

## Status and local testing

This is a Desktop-only candidate, not yet a catalog listing. Use an isolated Desktop profile for testing. Copy `desktop/plugin.js` to `$HERMES_HOME/desktop-plugins/icarus-flight/plugin.js` on the client, then run **Reload desktop plugins**. Remove the directory and reload to uninstall. Do not load a standalone prototype alongside this package.

**Catalog blocker:** The prototype uses the public composer, busy state and palette APIs, but the SDK does not yet provide the pane-local overlay and layout information it needs. It currently finds the composer, job drawer and transcript in the app's markup, reserves space above the composer, and uses temporary CSS highlights on rendered character ranges during a crash. These integrations need a supported SDK alternative before listing. Layout changes may break them.

## Data and permissions

The plugin runs in the Desktop renderer. It observes local pointer and input events, session activity, message layout and text-node positions. The send middleware returns the original draft unchanged. The crash effect measures text ranges locally; it does not send or store message text. Score, sound and mode preferences live in local storage. No external network requests, credentials, telemetry, background processes, shell commands, agent tools or Python runtime are required. All sprites and scenery are original Blender renders embedded as WebP images. The game synthesizes sound locally.

## Development

Edit `src/`, then run `python build.py` to assemble the single ESM file with its existing inline artwork table. No Blender installation is required. With pytest and Node installed, `python -m pytest -q` checks bundle parity, images, module syntax, animation and game physics. For the browser tests install Playwright, Chromium and Pillow, then run `python qa/check.py`, `python qa/skyline.py --game`, and the individual scripts under `qa/` from this directory.
