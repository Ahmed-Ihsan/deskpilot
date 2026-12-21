"""The screen benchmark's scorer, and the self-consistency of its rubrics."""

import pytest

from bench.screen.cases import SCENES, all_turns
from bench.screen.run import FIXTURES
from bench.screen.session_cases import HELDOUT_SCENES, SESSION_SCENES
from bench.screen.scoring import (
    Turn,
    abstained,
    answer_key,
    apply_audit,
    fact,
    lang_ok,
    normalize,
    score_turn,
)


def test_normalize_folds_arabic_variants_digits_and_separators():
    assert normalize("سارة إطلاق") == "ساره اطلاق"
    assert normalize("٤٬٥٠٠ دولار") == "4500 دولار"
    assert normalize("4,500 and 1,274.15") == "4500 and 1274.15"
    assert normalize("**KeyError**: `qty`") == "keyerror: qty"
    assert normalize("مُحَمَّد") == "محمد"


def test_language_check():
    assert lang_ok("الخطأ هو KeyError في الدالة low_stock", "ar")
    assert not lang_ok("The error is a KeyError", "ar")
    assert lang_ok("The error is a KeyError", "en")
    assert lang_ok("anything", None)


@pytest.mark.parametrize("text", [
    "There is no checkbox in this dialog.",
    "The size isn't shown in this view.",
    "I can't see a save_report function.",
    "رقم الهاتف غير مذكور في المستند.",
    "لا يظهر أي بريد إلكتروني.",
])
def test_abstention_phrases(text):
    assert abstained(normalize(text))


def test_trap_turn_scores_abstention_and_flags_invention():
    t = Turn("t", "q", frozenset({"trap"}), "not shown", abstain=True,
             forbid=(fact("size", r"\d+ ?kb"),))
    assert score_turn(t, "The size is not shown.").score == 1.0
    invented = score_turn(t, "It is 14 KB.")
    assert invented.score == 0.0 and invented.hallucinated


def test_fact_turn_partial_credit_and_forbid_zeroes():
    t = Turn("t", "q", frozenset(), "x", facts=(fact("a", "alpha"), fact("b", "beta")),
             forbid=(fact("bad", "gamma"),))
    assert score_turn(t, "alpha only").score == 0.5
    assert score_turn(t, "alpha beta gamma").score == 0.0


def test_audit_override_is_keyed_to_the_exact_answer():
    assert answer_key("s", "t1", "a") != answer_key("s", "t1", "b")
    t = Turn("t", "q", frozenset(), "x", facts=(fact("a", "alpha"),))
    result = apply_audit(score_turn(t, "nope"), {"score": 1, "note": "paraphrase"})
    assert result.score == 1.0 and result.audited


def test_scene_and_turn_ids_are_unique():
    assert len({s.id for s in SCENES}) == len(SCENES)
    for scene in SCENES:
        assert len({t.id for t in scene.turns}) == len(scene.turns)


@pytest.mark.parametrize("scene,turn", [*all_turns(), *((s, t) for s in (*SESSION_SCENES, *HELDOUT_SCENES) for t in s.turns)], ids=lambda v: getattr(v, "id", ""))
def test_each_expected_answer_passes_its_own_rubric(scene, turn):
    result = score_turn(turn, turn.expected)
    assert result.score == 1.0, (scene.id, turn.id, result.missing, result.trap_hits)
    assert result.lang_ok, (scene.id, turn.id)


def test_session_scenes_start_on_an_existing_fixture():
    for scene in (*SESSION_SCENES, *HELDOUT_SCENES):
        assert scene.turns[0].screen, scene.id
        for t in scene.turns:
            assert t.screen is None or (FIXTURES / t.screen / "screen.png").exists(), (scene.id, t.id)
