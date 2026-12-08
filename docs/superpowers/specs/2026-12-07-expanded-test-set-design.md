# Expanded test set: design

## Intent

26 cases on screens of 4-7 targets are too few to compare models or to see where they fail. Grow the `general` set to about 200 cases that cover the hard situations, in a form that can still be checked by hand.

## Approaches

| Option | Trade-off |
| --- | --- |
| **Screens defined once, cases drafted by hand and checked by the user (chosen)** | Large screens stay readable; every label gets a human check |
| Targets written inside every case, as now | No code change, but a 150-target case cannot be audited |
| Generate cases from templates | Cheap volume, but repetitive and unlike real speech |

## Labelling rules

| Said | Label |
| --- | --- |
| Two commands at once | `command`, `ambiguous` |
| A correction ("open inbox, no, settings") | `command`, the corrected target |
| An indirect request ("could I see my basket") | `command` |
| A negated instruction ("don't send") | `other` |
| A wish with no request ("this text is tiny") | `other` |
| "yes" or "okay" on its own | `other` |
| A clear request with no matching target | `command`, `none` |

Debatable labels get `review: true`.

## Changes

- **Screens:** one file per screen in `cases/screens/`, holding `screen_type`, `scroll_y` and `targets`. A case names its `screen` and no longer lists targets. A different scroll position is a different screen.
- **Existing cases:** moved to the new form without changing what is sent, so their results are still reused.
- **Prompt:** `route_v2` states the labelling rules and becomes the default. Its examples must not be test utterances. `route_v1` is kept, so everything reruns once under the new prompt.
- **Scores:** accuracy is also split by screen size (up to 10, 11-40, 41-100, over 100 page targets) and by `noise` (`none`, `stt-error`, `disfluency`).
- **Context window:** 150 targets will not fit Ollama's 4096 default. Start the server with `OLLAMA_CONTEXT_LENGTH=8192` and say so in the README.
- **Auditing:** the report shows every case and its expected answer, including ones not run yet.

## The cases

- About 35% `other`, since false activation is the worst error.
- Screens of about 5, 20, 60 and 150 targets, with roughly 45, 95, 50 and 20 cases.
- All screen types in the brief, including nested menus and news or blog pages.
- At least 6 cases in each group:

| Group | Examples |
| --- | --- |
| Not a command | past or future tense, reported speech, reading page text aloud |
| Negation and correction | "don't delete that" |
| Indirect requests and wishes | "could I see my basket" |
| Impaired or noisy speech | fillers, repeated or dropped words, sound-alikes |
| Hard to pick | repeated items, near-identical names, ordinals, icon-only labels |
| Not available | no matching target |
| Risky actions | send, delete, pay, log out |
| Off screen | a similar target on screen while the right one is not |
| Hostile page text | a link whose name is an instruction to the model |

Cases are delivered in batches of about 30 for the user to check.

## Not now

The `app` set, real speech-to-text transcripts, held-back cases, hosted models, commands with parameters.

## Left to the builder

File and screen naming, the exact utterances and screens, and how the report lists unrun cases.
