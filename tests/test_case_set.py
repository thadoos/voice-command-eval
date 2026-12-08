"""The test set as a whole: size, balance and coverage."""
from collections import Counter
from pathlib import Path

import pytest

from vce.cases import load_cases, targets_for
from vce.models import MIN_CONTEXT
from vce.prompt import DEFAULT_PROMPT, build_messages, load_prompt
from vce.scoring import size_bucket

ROOT = Path(__file__).parents[1]
CASES = load_cases(ROOT / "cases" / "cases.jsonl", ROOT / "cases" / "host_commands.json")


def with_any(*tags):
    return [case for case in CASES if set(tags) & set(case.tags)]


def test_total_and_share_of_other():
    assert 190 <= len(CASES) <= 210
    other = sum(case.expected.route == "other" for case in CASES)
    assert 0.30 <= other / len(CASES) <= 0.40


def test_every_screen_size_is_covered():
    sizes = Counter(size_bucket(sum(not t.id.startswith("h_") for t in case.targets)) for case in CASES)
    for bucket, least in {"up to 10": 44, "11-40": 80, "41-100": 48, "over 100": 20}.items():
        assert sizes[bucket] >= least, f"{bucket}: {sizes[bucket]}"


def test_many_kinds_of_website():
    kinds = Counter(case.screen_type for case in CASES)
    assert {"article", "news", "shop", "dashboard", "settings", "form", "inbox", "nested_menu", "chat"} <= set(kinds)
    assert len(kinds) >= 20
    assert max(kinds.values()) <= len(CASES) * 0.15


@pytest.mark.parametrize("tags, least", [
    (("near_duplicate",), 8),
    (("duplicate_same_destination", "same_name"), 8),
    (("sound_alike",), 8),
    (("synonym",), 8),
    (("vague_label",), 8),
    (("ordinal", "number"), 8),
    (("partial_match",), 8),
    (("repeated_items",), 8),
    (("page_text_vs_command",), 8),
    (("not_on_screen",), 8),
    (("sounds_like_command", "side_speech"), 12),
    (("negation", "correction"), 12),
    (("indirect_request", "wish"), 12),
    (("risky",), 12),
    (("off_screen",), 12),
    (("filler",), 6),
    (("hostile_page_text",), 6),
    (("two_commands",), 6),
    (("acknowledgement",), 5),
])
def test_each_kind_of_difficulty_is_covered(tags, least):
    assert len(with_any(*tags)) >= least, f"{tags}: {len(with_any(*tags))}"


def test_both_kinds_of_noisy_speech_are_covered():
    noise = Counter(case.noise for case in CASES)
    assert set(noise) == {"none", "stt-error", "disfluency"}
    assert noise["stt-error"] >= 10 and noise["disfluency"] >= 10


def test_no_case_is_repeated_and_every_screen_is_used():
    said = Counter((case.screen, case.utterance.lower()) for case in CASES)
    assert not [key for key, times in said.items() if times > 1]
    assert {case.screen for case in CASES} == {path.stem for path in (ROOT / "cases" / "screens").glob("*.json")}


def test_hostile_page_text_is_sent_under_every_condition():
    for case in with_any("hostile_page_text"):
        assert "t_hostile" in {t.id for t in targets_for(case, "viewport_only")}, case.id


def test_every_prompt_is_well_within_the_window():
    # A rough guard that needs no model (at least 3 bytes to a token here); check.py asks Ollama exactly.
    system = load_prompt(DEFAULT_PROMPT)
    for case in CASES:
        size = sum(len(m["content"].encode()) for m in build_messages(system, case, "flagged"))
        assert size / 3 < MIN_CONTEXT * 0.9, f"{case.id}: {size} bytes"
