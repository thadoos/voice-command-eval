# voice-command-eval: design

[The brief](../../brief.md) applies except where this note says otherwise.

## Intent

Find which open-weight or free models can route a spoken utterance for a website-agnostic voice navigation layer, and whether their confidence can be trusted. Feasibility under simulated conditions only.

## Approach

The brief's design: plain Python, one adapter function per access method, a runner that logs raw output to JSONL, and a scorer that reads only logs. Frameworks such as LangChain were ruled out in the brief: they add indirection and hide the raw output.

## Changes to the brief

### Routes (replaces `chat` / `navigate` / `action`)

| route | meaning | target |
| --- | --- | --- |
| `command` | The user wants the page or browser to do something | a target id, `none`, or `ambiguous` |
| `other` | Anything else: conversation, reading aloud, talking to someone nearby. The default when unsure | always `none` |

- There is no `chat` route, since a website need not have a chat.
- Browser versus on-page is read from the target id (`h_` means browser), not asked of the model. Report both.

### Metrics

- **False activation:** expected `other`, predicted `command`. The worse direction.
- **Missed command:** expected `command`, predicted `other`.
- **Wrong target:** both `command`, target not accepted.
- **Forced target:** a real target predicted where `none` or `ambiguous` was expected.

### Duplicate targets

- Duplicates that do the same thing (header and footer "Home"): `expected.target` is a list, and any member is correct.
- Duplicates that do different things (several "Reply"): `ambiguous`.

### Context conditions

| condition | targets sent | `in_viewport` shown |
| --- | --- | --- |
| `viewport_only` | in-viewport only | no |
| `whole_page` | all | no |
| `flagged` | all | yes |

- First round is `whole_page`. The `route_v1` prompt does not mention the viewport.
- Where the right answer differs, a case carries `expected_by_condition`.

### Host commands

Defined once in `cases/host_commands.json` and added to every case by the loader: back, forward, scroll down, scroll up, read aloud.

### Models and machines

- No supervisor or VPN endpoint. Milestone 2 is dropped. OpenRouter covers models too large to run locally.
- Start on the Mac (M3 Pro, 18 GB), Python 3.12. Free disk is about 14 GB, so check before pulling models.
- Thinking is off by default. Thinking-on is a separate `models.yaml` entry.

### Jev

The brief's design now fits: a yes/no "is this a command" gives the route, and a Choice gives the target.

## Later, not now

Developers adding their own commands. A custom command is just another target (`id`, `name`, optional `context`), so the format needs no change. Nothing is built for it in this version.

## Left to the builder

Module layout beyond brief section 15, retry settings, table and plot styling.
