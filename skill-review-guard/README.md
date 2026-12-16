# Skill Review Guard

Keep a model available for chat without letting its automatic reviews rewrite skills shared with other models. The exclusion list starts empty. This experimental Labs plugin is unsupported.

## Setup

Use a Hermes build with the `pre_background_review` hook. Older builds cannot enforce the list, even if the settings appear.

```sh
hermes plugins install NousResearch/hermes-labs-plugins#skill-review-guard --enable
hermes plugins config skill-review-guard
```

In **Settings → Plugins → Skill Review Guard**, enter a list in **Excluded review models**, for example `["gpt-4.1-mini", "vendor/model-id"]`. Save it. Use `[]` to clear the list.

Or merge these keys into the active profile’s `config.yaml`, keeping your other enabled plugins:

```yaml
plugins:
  enabled:
    - skill-review-guard
  entries:
    skill-review-guard:
      settings:
        excluded_models:
          - gpt-4.1-mini
          - vendor/model-id
```

## What changes

- Hermes checks the **review model**, not necessarily the chat model. If you route `auxiliary.background_review` to a stronger model, that model can still improve skills unless you list it too.
- A bare ID matches the last part of a model ID: `tiny` matches `tiny` and `org/tiny`, not `tiny-plus`. An ID with a slash matches the entire ID. Matching ignores case and surrounding spaces. No wildcards or automatic model rankings.
- For a listed reviewer, Hermes skips automatic skill-only runs before inference. If memory is due, it can still review memory but cannot call `skill_manage`, even if that tool is in `extra_tools`.
- Foreground tool calls, explicit `/refine`, and the separate skill curator are unchanged. This is a preference, not a sandbox: it does not restrict other tools you explicitly grant, and a missing or failed hook does not stop reviews.
