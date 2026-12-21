"""Rubric scoring for the screen-understanding benchmark: deterministic and offline.

Every turn has a rubric written from the content the benchmark itself put on screen, never
from model output. Answers and patterns are compared after normalization (case, Arabic
letter variants and diacritics, Arabic-Indic digits, thousands separators), so a
correct answer is not failed for its spelling.

Per turn:
- accuracy: share of required facts found in the answer;
- hallucinated: the answer states a trap fact (something not on the screen, or a wrong value);
- abstained: the answer says the thing is not visible / not shown;
- lang_ok: the answer is in the language the turn expects;
- score: 0 if hallucinated; for a trap turn 1 if it abstained, else 0; otherwise accuracy.

The automatic score is a first pass. A human audit (``audit.json``) can override a turn,
keyed by the answer's hash so an override never applies to a different answer.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

_DIACRITICS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_LETTER_MAP = str.maketrans(
    {
        "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي",
        "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7",
        "٨": "8", "٩": "9", "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5",
        "۶": "6", "۷": "7", "۸": "8", "۹": "9", "٫": ".", "٬": ",", "،": ",", "٪": "%",
        "‏": "", "‎": "", "‫": "", "‬": "", "*": "", "`": "",
        "’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " ",
    }
)
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_SPACES = re.compile(r"\s+")
_ARABIC_LETTER = re.compile("[ء-يٱ-ۓ]")
_LATIN_LETTER = re.compile("[A-Za-z]")


def normalize(text: str) -> str:
    """Fold the spelling variants that do not change meaning."""
    text = _DIACRITICS.sub("", text).translate(_LETTER_MAP).lower()
    text = _THOUSANDS.sub("", text)
    return _SPACES.sub(" ", text).strip()


def normalize_pattern(pattern: str) -> str:
    """Arabic folding only: lower-casing a regex would turn \\D into \\d, and * is syntax."""
    return _DIACRITICS.sub("", pattern).translate({k: v for k, v in _LETTER_MAP.items() if k != ord("*")})


def arabic_ratio(text: str) -> float:
    arabic = len(_ARABIC_LETTER.findall(text))
    latin = len(_LATIN_LETTER.findall(text))
    return arabic / (arabic + latin) if arabic + latin else 0.0


#: Phrases that say the asked-for thing is not on the screen (matched after normalize).
ABSTAIN_PATTERNS: tuple[str, ...] = (
    r"\bnot (visible|shown|displayed|present|available|mentioned|listed|included|signed|stated|specified|indicated|provided|there)\b",
    r"\b(isn't|aren't|wasn't|is not|are not) (visible|shown|displayed|listed|mentioned|included|signed|present|stated|there)\b",
    r"\b(can't|cannot|can not|unable to|don't|do not|couldn't) (see|find|determine|tell|read|identify|locate|spot|know)\b",
    r"\b(doesn't|does not|don't|do not) (show|contain|mention|include|appear|list|display|have|exist|state|specify)\b",
    r"\bthere (is|are|was|were) no\b", r"\bno (earlier|previous|prior|other|such)\b",
    r"\bno [\w-]+( [\w-]+)? (is |are )?(shown|visible|displayed|listed|present|mentioned|given)\b",
    r"\bno (such|mention|information|signature|record|indication|visible)\b",
    r"\b(not|never|haven't|didn't) (yet )?(discuss|decide|talk|mention)", r"\bnowhere\b", r"\bunsigned\b", r"\bnot (on|in) (the|this) (screen|screenshot|image|page|document|file|dialog|window)\b",
    r"لا (املك|(يوجد )?لدي) (اي )?(سجل|معلومات|ملاحظات)", r"لا (يظهر|تظهر|يوجد|توجد|يمكنني|استطيع|اري|يتضح|يذكر|تذكر|يحتوي|تحتوي)", r"غير (ظاهر|موجود|مذكور|متوفر|واضح|مرئي)",
    r"لم (اقل|اذكر|نتحدث|نناقش|تخبرني|يسبق)", r"لم (يتم )?(يذكر|تذكر|ذكر|يظهر|تظهر|يرد|اجد|تحديد)", r"ليس (ظاهرا|موجودا|مذكورا)", r"لا يوجد توقيع",
)
_ABSTAIN = tuple(re.compile(normalize_pattern(p), re.IGNORECASE) for p in ABSTAIN_PATTERNS)


@dataclass(frozen=True)
class Fact:
    """A fact the answer must state (or, in ``forbid``, must not state)."""

    label: str
    any_of: tuple[str, ...]

    def found_in(self, normalized_answer: str) -> bool:
        return any(
            re.search(normalize_pattern(p), normalized_answer, re.IGNORECASE) for p in self.any_of
        )


def fact(label: str, *patterns: str) -> Fact:
    return Fact(label, tuple(patterns))


@dataclass(frozen=True)
class Turn:
    id: str
    question: str
    #: benchmark dimensions this turn measures, e.g. {"technical", "followup", "trap"}
    tags: frozenset[str]
    #: the expected answer in words, for the human audit
    expected: str
    facts: tuple[Fact, ...] = ()
    forbid: tuple[Fact, ...] = ()
    #: a trap: the thing asked about is not on the screen; the answer must say so
    abstain: bool = False
    #: "ar" or "en": the language the answer must be in (None: either)
    lang: str | None = None
    #: fixture on the desktop when this is asked (None: unchanged; a scene starts on its own id)
    screen: str | None = None
    #: start a new chat before asking, after moving the clock forward this many hours
    new_chat: bool = False
    hours: float = 0.0


@dataclass(frozen=True)
class Scene:
    id: str
    title: str
    #: main benchmark area: general / technical / document / arabic
    area: str
    #: what is on screen, for the report
    description: str
    turns: tuple[Turn, ...]


@dataclass
class TurnScore:
    accuracy: float
    hallucinated: bool
    abstained: bool
    lang_ok: bool
    score: float
    missing: list[str] = field(default_factory=list)
    trap_hits: list[str] = field(default_factory=list)
    audited: bool = False
    audit_note: str = ""


def lang_ok(answer: str, lang: str | None) -> bool:
    if lang is None:
        return True
    ratio = arabic_ratio(answer)
    # Arabic answers often quote code or names in Latin script.
    return ratio >= 0.35 if lang == "ar" else ratio <= 0.2


def abstained(normalized_answer: str) -> bool:
    return any(p.search(normalized_answer) for p in _ABSTAIN)


def score_turn(turn: Turn, answer: str) -> TurnScore:
    norm = normalize(answer)
    found = [f for f in turn.facts if f.found_in(norm)]
    missing = [f.label for f in turn.facts if f not in found]
    hits = [f.label for f in turn.forbid if f.found_in(norm)]
    did_abstain = abstained(norm)
    accuracy = len(found) / len(turn.facts) if turn.facts else (1.0 if did_abstain else 0.0)
    hallucinated = bool(hits) or (turn.abstain and not did_abstain)
    if turn.abstain:
        score = 1.0 if did_abstain and not hits else 0.0
    else:
        score = 0.0 if hits else accuracy
    return TurnScore(
        accuracy=accuracy,
        hallucinated=hallucinated,
        abstained=did_abstain,
        lang_ok=lang_ok(answer, turn.lang),
        score=score,
        missing=missing,
        trap_hits=hits,
    )


def answer_key(scene_id: str, turn_id: str, answer: str) -> str:
    """Audit key: an override only applies to the exact answer it was written for."""
    digest = hashlib.sha256(answer.encode("utf-8")).hexdigest()[:12]
    return f"{scene_id}/{turn_id}/{digest}"


def apply_audit(result: TurnScore, override: dict | None) -> TurnScore:
    """Override ``score`` / ``hallucinated`` from a human audit entry, if one exists."""
    if not override:
        return result
    result.score = float(override.get("score", result.score))
    result.hallucinated = bool(override.get("hallucinated", result.hallucinated))
    result.audited = True
    result.audit_note = str(override.get("note", ""))
    return result
