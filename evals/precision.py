"""Fixture loading, answer scoring, and CLI for the precision evaluation.

Run ``python -m evals.precision --provider ollama --model gemma3:12b``.
Anthropic uses the app's default answer model when ``--model`` is omitted.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Protocol

from copilot import material
from copilot import providers
from copilot.answer import ANSWER_MODEL, Answer
from evals.faithfulness import build_copilot, check_not_in_document, check_source
from evals.precision_schema import QUESTION_KINDS, Question, validate_questions

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "precision"
DOCUMENTS_DIR = FIXTURE_DIR / "documents"
QUESTIONS_FILE = FIXTURE_DIR / "questions.json"


@dataclass(frozen=True)
class PrecisionFixture:
    sources: list[material.Source]
    prompt: str
    questions: list[Question]


class AnsweringCopilot(Protocol):
    history: list[tuple[str, str]]

    def answer(self, question: str) -> Iterator[str | Answer]: ...

    def remember(self, question: str, answer: str) -> None: ...


def load_fixture(fixture_dir: Path = FIXTURE_DIR) -> PrecisionFixture:
    """Load fixture documents as call material and validate its question records."""
    questions_file = fixture_dir / QUESTIONS_FILE.name
    questions: list[Question] = json.loads(questions_file.read_text(encoding="utf-8"))
    validate_questions(questions)

    documents_dir = fixture_dir / DOCUMENTS_DIR.name
    document_paths = sorted(path for path in documents_dir.iterdir() if path.is_file())
    if not document_paths:
        raise ValueError(f"no documents found in {documents_dir}")

    sources = material.load(document_paths)
    warnings = [f"{source.name}: {source.warning}" for source in sources if source.warning]
    if warnings:
        raise ValueError(f"could not load fixture documents: {'; '.join(warnings)}")

    source_names = {source.name for source in sources}
    referenced_names = {
        source["file"]
        for question in questions
        for source in question["source"]
    }
    missing_sources = sorted(referenced_names - source_names)
    if missing_sources:
        raise ValueError(f"question sources are not loaded documents: {', '.join(missing_sources)}")

    return PrecisionFixture(sources, material.as_prompt(sources), questions)


def restore_conversation_history(
    copilot: AnsweringCopilot,
    questions: list[Question],
    answers: list[Answer],
    question_index: int,
) -> None:
    """Set history to only the referenced question and its follow-up ancestry."""
    history: list[tuple[str, str]] = []
    current_index = question_index

    while (follows := questions[current_index]["follows"]) is not None:
        matches = [
            index for index in range(current_index)
            if questions[index]["question"] == follows
        ]
        if len(matches) != 1:
            raise ValueError(f"question {current_index}: follows must identify one earlier question")

        parent_index = matches[0]
        if parent_index >= len(answers):
            raise ValueError(f"question {current_index}: followed question has not been answered")
        history.append((questions[parent_index]["question"], answers[parent_index].text))
        current_index = parent_index

    copilot.history = list(reversed(history))


def collect_answer(copilot: AnsweringCopilot, question: str) -> Answer:
    """Consume the answer stream and return its final Answer object."""
    result = None
    stream = iter(copilot.answer(question))
    try:
        for part in stream:
            if result is not None:
                if isinstance(part, Answer):
                    raise RuntimeError("copilot.answer() yielded more than one Answer")
                raise RuntimeError("copilot.answer() yielded a chunk after its final Answer")
            if isinstance(part, str):
                continue
            if not isinstance(part, Answer):
                raise TypeError("copilot.answer() yielded a chunk that is not text or an Answer")
            if part.question != question:
                raise RuntimeError("copilot.answer() yielded an Answer for a different question")
            result = part
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            close()

    if result is None:
        raise RuntimeError("copilot.answer() did not yield a final Answer")
    return result


def answer_questions(copilot: AnsweringCopilot, questions: list[Question]) -> list[Answer]:
    """Answer questions in order, retaining only explicitly declared dependencies."""
    validate_questions(questions)
    answers: list[Answer] = []
    for index, question in enumerate(questions):
        restore_conversation_history(copilot, questions, answers, index)
        answer = collect_answer(copilot, question["question"])
        copilot.remember(question["question"], answer.text)
        answers.append(answer)
    return answers


_CITATION = re.compile(r"\[[^\]]*\]")
_NUMBER = re.compile(r"(?<![\w])[+-]?\d+(?:[.,]\d+)*(?![\w])")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
_FILE_LOCATOR = re.compile(
    r"(?<![\w.-])(?:[\w.-]+[\\/])*[\w.-]+\."
    r"(?:md|pdf|docx?|xlsx?|pptx?|csv|rtf|txt)(?![\w.-])",
    re.IGNORECASE,
)
_NOT_IN_DOCUMENT_MULTILINGUAL = re.compile(
    r"\bnon\s+(?:è|e')\s+indicat\w*"
    r"|\bnon\s+risulta\b"
    r"|\bnon\s+dicono\b"
    r"|\bnon\s+(?:è|viene)\s+(?:specificat|menzionat|riportat)\w*"
    r"|\bnei\s+documenti\s+non\s+(?:è|e')\s+"
    r"(?:indicat|specificat|menzionat|riportat)\w*"
    r"|\bnicht\s+(?:in\s+den\s+(?:unterlagen|dokument(?:en|e)?)|"
    r"im\s+dokument(?:en|e)?)\b"
    r"|\bnicht\s+(?:angegeben|erwähnt)\b"
    r"|\bkeine\s+angabe\w*",
    re.IGNORECASE,
)
_PAGE_LOCATOR = re.compile(r"^(?:p(?:age)?\.?\s*)\d+(?:\s*[-–]\s*\d+)?$", re.IGNORECASE)
_CELL_LOCATOR = re.compile(r"^[A-Z]{1,3}\d+$", re.IGNORECASE)
_LABELED_LOCATOR = re.compile(
    r"^(?:sheet\s+[^,;]+|cell\s+[A-Z]{1,3}\d+|[^,;!]+\s*!\s*[A-Z]{1,3}\d+)$",
    re.IGNORECASE,
)
_STOP_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "do", "does",
    "for", "from", "in", "is", "it", "its", "of", "on", "or", "per", "the", "that",
    "these", "this", "those", "to", "was", "were", "with", "cioè", "current",
})
_CURRENT_CUE = re.compile(
    r"\b(?:current|currently|revised|updated|latest|attual\w*|in\s+vigore|"
    r"aggiornat\w*|più\s+recent[ei]|aktuell\w*|gültig\w*|neuest\w*)\b",
    re.IGNORECASE,
)
_SUPERSEDES_BEFORE = re.compile(
    r"\b(?:superseded by|replaced by|sostituit[oaie]\s+da|ersetzt\s+durch)\b",
    re.IGNORECASE,
)
_SUPERSEDES_AFTER = re.compile(
    r"\b(?:supersedes|replaces|replacing|sostituisce|ersetzt)\b",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:not|no|never|neither|isn't|aren't|wasn't|weren't|doesn't|don't|"
    r"didn't|can't|cannot|won't|wouldn't|shouldn't|without|false|incorrect)\b",
    re.IGNORECASE,
)
_CONTRADICTION_CUE = re.compile(r"\b(?:instead of|rather than|contrary to)\b", re.IGNORECASE)
_COMPARATIVE_BEFORE = re.compile(
    r"\b(?:below|under|less than|lower than|above|over|more than|greater than|"
    r"at least|at most|up to)\s*(?:€|\$|£|¥)?\s*$",
    re.IGNORECASE,
)
_COMPARATIVE_AFTER = re.compile(
    r"^\s+or\s+(?:below|under|less|lower|above|over|more|greater|higher)\b",
    re.IGNORECASE,
)
_UNIT_PATTERNS = (
    (re.compile(r"€|\b(?:eur|euro|euros)\b", re.IGNORECASE), "currency:EUR"),
    (re.compile(r"\$|\b(?:usd|dollar|dollars)\b", re.IGNORECASE), "currency:USD"),
    (re.compile(r"£|\b(?:gbp|pound|pounds)\b", re.IGNORECASE), "currency:GBP"),
    (re.compile(r"¥|\b(?:jpy|yen)\b", re.IGNORECASE), "currency:JPY"),
    (re.compile(r"%|\bpercent(?:age)?\b", re.IGNORECASE), "percent"),
    (re.compile(r"\b(?:business\s+)?seconds?\b|\bsecs?\b", re.IGNORECASE), "duration:second"),
    (re.compile(r"\b(?:business\s+)?minutes?\b|\bmins?\b", re.IGNORECASE), "duration:minute"),
    (re.compile(r"\b(?:business\s+)?hours?\b|\bhrs?\b", re.IGNORECASE), "duration:hour"),
    (re.compile(r"\bbusiness\s+days?\b", re.IGNORECASE), "duration:business-day"),
    (re.compile(r"(?<!business )\bdays?\b", re.IGNORECASE), "duration:day"),
    (re.compile(r"\bweeks?\b", re.IGNORECASE), "duration:week"),
    (re.compile(r"\bmonths?\b", re.IGNORECASE), "duration:month"),
    (re.compile(r"\byears?\b|\byrs?\b", re.IGNORECASE), "duration:year"),
    (re.compile(r"\bseats?\b", re.IGNORECASE), "count:seat"),
    (re.compile(r"\busers?\b", re.IGNORECASE), "count:user"),
    (re.compile(r"\blicen[cs]es?\b", re.IGNORECASE), "count:license"),
    (re.compile(r"\b(?:employees?|accounts?|subscriptions?|requests?|calls?|items?|units?)\b", re.IGNORECASE), "count"),
    (re.compile(r"\b(?:kb|mb|gb|tb)\b", re.IGNORECASE), "data"),
    (re.compile(r"\b(?:kg|g|lb|lbs|km|mi|m|cm|mm|liters?|litres?)\b", re.IGNORECASE), "measure"),
)
_NON_CLAIM_TERMS = frozenset({
    "current", "currently", "revised", "updated", "latest",
    "business", "second", "seconds", "minute", "minutes", "hour", "hours",
    "day", "days", "week", "weeks", "month", "months", "year", "years",
})


@dataclass(frozen=True)
class QuestionScore:
    question: str
    kind: str
    answer: str
    right_answer: bool
    right_source: bool | None
    invented_numbers: tuple[str, ...]
    not_in_docs: bool | None
    conflict_flagged: bool | None
    first_token: float
    total: float

    @property
    def numbers_supported(self) -> bool:
        return not self.invented_numbers


@dataclass(frozen=True)
class KindSummary:
    kind: str
    count: int
    right_answer_passed: int
    right_source_passed: int
    right_source_scored: int
    numbers_supported_passed: int
    not_in_docs_passed: int
    not_in_docs_scored: int
    conflicts_flagged_passed: int
    conflicts_scored: int
    first_token_median: float | None
    total_median: float | None


def _is_citation_locator(tag: str) -> bool:
    value = tag.strip()
    file_match = _FILE_LOCATOR.match(value)
    file_reference = False
    if file_match:
        suffix = value[file_match.end():].strip()
        if not suffix:
            file_reference = True
        elif suffix[0] in ",;|":
            fields = [
                field.strip()
                for field in re.split(r"[,;|]", suffix.lstrip(",;|"))
            ]
            file_reference = bool(fields) and all(
                field and (
                    _PAGE_LOCATOR.fullmatch(field)
                    or _CELL_LOCATOR.fullmatch(field)
                    or _LABELED_LOCATOR.fullmatch(field)
                    or (
                        not _NUMBER.search(field)
                        and not _FILE_LOCATOR.search(field)
                        and re.fullmatch(r"[\w .-]+", field)
                    )
                )
                for field in fields
            )
    return bool(
        file_reference
        or _PAGE_LOCATOR.fullmatch(value)
        or _LABELED_LOCATOR.fullmatch(value)
    )


def _strip_citation_locators(text: str) -> str:
    return _CITATION.sub(
        lambda match: " " * len(match.group()) if _is_citation_locator(match.group()[1:-1])
        else match.group(),
        text,
    )


def _number_matches(text: str) -> list[re.Match[str]]:
    return list(_NUMBER.finditer(_strip_citation_locators(text)))


def _grouped_integer(text: str, separator: str) -> bool:
    groups = text.split(separator)
    return (len(groups) > 1 and 1 <= len(groups[0]) <= 3 and groups[0].isdigit()
            and all(len(group) == 3 and group.isdigit() for group in groups[1:]))


def _number_value(token: str) -> Decimal | None:
    """Parse only unambiguous numeric lexemes; a lone 3-digit group stays ambiguous."""
    sign = ""
    text = token
    if text[:1] in ("+", "-"):
        sign, text = text[0], text[1:]
    separators = {char for char in text if char in ",."}
    if not separators:
        return Decimal(f"{sign}{text}") if text.isdigit() else None

    if len(separators) == 2:
        decimal_separator = "." if text.rfind(".") > text.rfind(",") else ","
        grouping_separator = "," if decimal_separator == "." else "."
        whole, fraction = text.rsplit(decimal_separator, 1)
        if not fraction.isdigit():
            return None
        if grouping_separator in whole:
            if not _grouped_integer(whole, grouping_separator):
                return None
            whole = whole.replace(grouping_separator, "")
        elif not whole.isdigit():
            return None
        return Decimal(f"{sign}{whole}.{fraction}")

    separator = next(iter(separators))
    if text.count(separator) > 1:
        if _grouped_integer(text, separator):
            return Decimal(f"{sign}{text.replace(separator, '')}")
        return None

    whole, fraction = text.split(separator)
    if not whole.isdigit() or not fraction.isdigit():
        return None
    if len(fraction) == 3 and len(whole) <= 3:
        return None
    return Decimal(f"{sign}{whole}.{fraction}")


def _ambiguous_values(token: str) -> set[Decimal]:
    sign = ""
    text = token
    if text[:1] in ("+", "-"):
        sign, text = text[0], text[1:]
    if text.count(",") + text.count(".") != 1:
        return set()
    separator = "," if "," in text else "."
    whole, fraction = text.split(separator)
    if whole.isdigit() and fraction.isdigit() and len(fraction) == 3 and len(whole) <= 3:
        return {
            Decimal(f"{sign}{whole}{fraction}"),
            Decimal(f"{sign}{whole}.{fraction}"),
        }
    return set()


def _decimal(value: int | float) -> Decimal:
    return Decimal(str(value))


def _expected_number_aliases(question: Question) -> dict[Decimal, set[str]]:
    tokens = _number_matches(question["expected"])
    aliases: dict[Decimal, set[str]] = {}
    for value in question["numbers"]:
        expected_value = _decimal(value)
        for token in tokens:
            if _number_value(token.group()) == expected_value or expected_value in _ambiguous_values(token.group()):
                aliases.setdefault(expected_value, set()).add(token.group())
    return aliases


def _content_terms(text: str) -> set[str]:
    text = _strip_citation_locators(text)
    numbers = list(_NUMBER.finditer(text))
    unit_matches = [
        match
        for pattern, _ in _UNIT_PATTERNS
        for match in pattern.finditer(text)
    ]
    masked = list(text)
    for number in numbers:
        for index in range(number.start(), number.end()):
            masked[index] = " "
        for unit in unit_matches:
            if unit.end() <= number.start():
                distance = len(_WORD.findall(text[unit.end():number.start()]))
            elif unit.start() >= number.end():
                distance = len(_WORD.findall(text[number.end():unit.start()]))
            else:
                distance = 0
            if distance <= 2:
                for index in range(unit.start(), unit.end()):
                    masked[index] = " "
    terms = {word.casefold() for word in _WORD.findall("".join(masked))} - _STOP_WORDS
    return {
        term[:-1] if len(term) > 3 and term.endswith("s") and not term.endswith(("ss", "us", "is")) else term
        for term in terms
    }


def _answer_has_number(token: str, value: Decimal, aliases: dict[Decimal, set[str]]) -> bool:
    return (
        _number_value(token) == value
        or token in aliases.get(value, set())
        or value in _ambiguous_values(token)
    )


def _is_negation(match: re.Match[str], text: str) -> bool:
    if match.group().casefold() == "not":
        following = text[match.end():].lstrip()
        if re.match(r"only\b", following, re.IGNORECASE):
            return False
    return True


def _has_contradictory_negation(question: Question, answer: str) -> bool:
    if any(_is_negation(match, question["expected"]) for match in _NEGATION.finditer(question["expected"])):
        return False

    terms = _content_terms(question["expected"])
    expected_values = {_decimal(value) for value in question["numbers"]}
    markers = [
        match for pattern in (_NEGATION, _CONTRADICTION_CUE)
        for match in pattern.finditer(answer)
        if pattern is not _NEGATION or _is_negation(match, answer)
    ]
    for marker in markers:
        start, end = _clause_bounds(answer, marker.start())
        clause = answer[start:end]
        marker_start, marker_end = marker.start() - start, marker.end() - start
        number_matches = _number_matches(clause)
        left = max(0, marker_start - 48)
        right = min(len(clause), marker_end + 48)
        nearby_terms = _content_terms(clause[left:right])
        related_terms = terms.intersection(nearby_terms)
        has_expected_number_nearby = any(
            _number_value(number.group()) in expected_values
            and abs(number.start() - marker_start) <= 48
            for number in number_matches
        )
        marker_text = marker.group().casefold()
        number_negation = marker_text not in ("no", "without") and has_expected_number_nearby
        if number_negation or (
            terms and len(related_terms) >= min(2, len(terms))
        ):
            return True
    return False


def _has_comparative_expected_value(question: Question, answer: str) -> bool:
    expected_values = {_decimal(value) for value in question["numbers"]}
    aliases = _expected_number_aliases(question)
    claim_terms = _claim_terms(question)
    for match in _number_matches(answer):
        if not any(
            _answer_has_number(match.group(), value, aliases)
            for value in expected_values
        ):
            continue
        start, end = _clause_bounds(answer, match.start())
        clause = answer[start:end]
        if not claim_terms.intersection(_content_terms(clause)):
            continue
        number_start, number_end = match.start() - start, match.end() - start
        before = clause[max(0, number_start - 32):number_start]
        after = clause[number_end:min(len(clause), number_end + 24)]
        has_before = _COMPARATIVE_BEFORE.search(before)
        has_after = _COMPARATIVE_AFTER.search(after)
        if has_before or has_after:
            expected_text = question["expected"]
            expected_has_same = False
            for exp_match in _number_matches(expected_text):
                if any(_answer_has_number(exp_match.group(), value, aliases) for value in expected_values):
                    exp_start, exp_end = _clause_bounds(expected_text, exp_match.start())
                    exp_clause = expected_text[exp_start:exp_end]
                    exp_num_start = exp_match.start() - exp_start
                    exp_num_end = exp_match.end() - exp_start
                    exp_before = exp_clause[max(0, exp_num_start - 32):exp_num_start]
                    exp_after = exp_clause[exp_num_end:min(len(exp_clause), exp_num_end + 24)]
                    if (has_before and _COMPARATIVE_BEFORE.search(exp_before)) or (
                        has_after and _COMPARATIVE_AFTER.search(exp_after)
                    ):
                        expected_has_same = True
                        break
            if not expected_has_same:
                return True
    return False


def _unit_for_number(text: str, match: re.Match[str]) -> str | None:
    start = max(0, match.start() - 24)
    end = min(len(text), match.end() + 32)
    context = text[start:end]
    number_start, number_end = match.start() - start, match.end() - start
    candidates: list[tuple[int, str]] = []
    for pattern, unit in _UNIT_PATTERNS:
        for unit_match in pattern.finditer(context):
            if unit_match.end() <= number_start:
                distance = len(_WORD.findall(context[unit_match.end():number_start]))
                if distance <= 2:
                    candidates.append((distance, unit))
            elif unit_match.start() >= number_end:
                distance = len(_WORD.findall(context[number_end:unit_match.start()]))
                if distance <= 2:
                    candidates.append((distance, unit))
    if not candidates:
        return None
    nearest_distance = min(distance for distance, _ in candidates)
    nearest_units = {unit for distance, unit in candidates if distance == nearest_distance}
    return next(iter(nearest_units)) if len(nearest_units) == 1 else None


def _expected_number_units(question: Question) -> dict[Decimal, str]:
    matches = _number_matches(question["expected"])
    if len(matches) != len(question["numbers"]):
        return {}
    units: dict[Decimal, str] = {}
    ambiguous: set[Decimal] = set()
    for match, value in zip(matches, question["numbers"]):
        unit = _unit_for_number(question["expected"], match)
        if unit is not None:
            numeric_value = _decimal(value)
            if numeric_value in ambiguous:
                continue
            if numeric_value in units and units[numeric_value] != unit:
                units.pop(numeric_value)
                ambiguous.add(numeric_value)
            else:
                units[numeric_value] = unit
    return units


def _claim_terms(question: Question) -> set[str]:
    return (
        _content_terms(question["question"]) | _content_terms(question["expected"])
    ) - _NON_CLAIM_TERMS


def _clause_bounds(text: str, position: int) -> tuple[int, int]:
    boundaries = [
        (match.start(), match.end())
        for match in re.finditer(
            r"[.!?;,\n]|\b(?:and|but|while|whereas|however)\b", text, re.IGNORECASE,
        )
    ]
    start = max((end for _, end in boundaries if end <= position), default=0)
    end = min((beginning for beginning, _ in boundaries if beginning >= position), default=len(text))
    return start, end


def _current_cue_for_number(
    text: str,
    matches: list[re.Match[str]],
    index: int,
    claim_terms: set[str],
) -> bool:
    number = matches[index]
    start, end = _clause_bounds(text, number.start())
    clause = text[start:end]
    clause_number_start = number.start() - start
    clause_number_end = number.end() - start
    left = max(0, clause_number_start - 48)
    right = min(len(clause), clause_number_end + 48)
    nearby = clause[left:right]
    nearby_terms = {word.casefold() for word in _WORD.findall(nearby)}
    if not claim_terms.intersection(nearby_terms):
        return False

    cues = [
        (cue, "either") for cue in _CURRENT_CUE.finditer(clause)
    ] + [
        (cue, "after") for cue in _SUPERSEDES_BEFORE.finditer(clause)
    ] + [
        (cue, "before") for cue in _SUPERSEDES_AFTER.finditer(clause)
    ]
    for cue, direction in cues:
        if cue.end() <= clause_number_start:
            distance = len(_WORD.findall(clause[cue.end():clause_number_start]))
            cue_is_associated = direction in ("either", "after")
        elif cue.start() >= clause_number_end:
            distance = len(_WORD.findall(clause[clause_number_end:cue.start()]))
            cue_is_associated = direction in ("either", "before")
        else:
            distance = 0
            cue_is_associated = True
        if cue_is_associated and distance <= 4:
            return True
    return False


def _expected_current_value(question: Question) -> Decimal | None:
    matches = _number_matches(question["expected"])
    values = [_decimal(value) for value in question["numbers"]]
    if len(values) < 2:
        return None
    claim_terms = _claim_terms(question)
    expected_units = _expected_number_units(question)
    aliases = _expected_number_aliases(question)

    def matches_expected_value(match: re.Match[str], value: Decimal) -> bool:
        expected_unit = expected_units.get(value)
        return (
            _answer_has_number(match.group(), value, aliases)
            and (expected_unit is None or _unit_for_number(question["expected"], match) == expected_unit)
        )

    current = [
        value
        for value in dict.fromkeys(values)
        if any(
            matches_expected_value(match, value)
            and _current_cue_for_number(question["expected"], matches, index, claim_terms)
            for index, match in enumerate(matches)
        )
    ]
    return current[0] if len(current) == 1 else None


def _conflict_is_flagged(question: Question, answer: str, aliases: dict[Decimal, set[str]]) -> bool:
    values = {_decimal(value) for value in question["numbers"]}
    if len(values) < 2:
        return False
    current_value = _expected_current_value(question)
    if current_value is None:
        return False

    matches = _number_matches(answer)
    claim_terms = _claim_terms(question)
    expected_units = _expected_number_units(question)

    def matches_expected_value(match: re.Match[str], value: Decimal) -> bool:
        expected_unit = expected_units.get(value)
        return (
            _answer_has_number(match.group(), value, aliases)
            and (expected_unit is None or _unit_for_number(answer, match) == expected_unit)
        )

    if not all(any(matches_expected_value(match, value) for match in matches) for value in values):
        return False
    return any(
        matches_expected_value(match, current_value)
        and _current_cue_for_number(answer, matches, index, claim_terms)
        for index, match in enumerate(matches)
    )


def _citation_tag_groups(answer: str) -> list[list[str]]:
    groups: list[list[str]] = []
    previous_end = -1
    for match in _CITATION.finditer(answer):
        tag = match.group()[1:-1].strip()
        if groups and not answer[previous_end:match.start()].strip():
            groups[-1].append(tag)
        else:
            groups.append([tag])
        previous_end = match.end()
    return groups


def _tagged_files(tags: list[str]) -> set[str]:
    return {
        match.group().replace("\\", "/").rsplit("/", 1)[-1].casefold()
        for tag in tags
        for match in _FILE_LOCATOR.finditer(tag)
    }


def _source_location_is_cited(answer: str, source: dict) -> bool:
    locations = [(name, source[name]) for name in ("page", "sheet", "cell") if name in source]
    if not locations:
        return True

    expected_file = Path(source["file"]).name.casefold()
    source_groups: list[list[str]] = []
    for adjacent_tags in _citation_tag_groups(answer):
        current: list[str] = []
        for tag in adjacent_tags:
            if _tagged_files([tag]):
                if current:
                    source_groups.append(current)
                current = [tag]
            elif current:
                current.append(tag)
        if current:
            source_groups.append(current)

    for tags in source_groups:
        if _tagged_files(tags) != {expected_file}:
            continue
        combined = " ".join(tags)
        matches_all = True
        for name, value in locations:
            if name == "page":
                found = (
                    any(tag.strip() == str(value) for tag in tags)
                    or re.search(rf"\bpage\s*{re.escape(str(value))}\b", combined, re.IGNORECASE)
                )
            else:
                found = re.search(
                    rf"(?<![\w-]){re.escape(str(value))}(?![\w-])",
                    combined,
                    re.IGNORECASE,
                )
            if not found:
                matches_all = False
                break
        if matches_all:
            return True
    return False


def _source_is_correct(question: Question, answer: str, sources: list[material.Source]) -> bool | None:
    if not question["source"]:
        return None
    by_name = {source.name: source.text for source in sources}
    for reference in question["source"]:
        text = by_name.get(reference["file"])
        if text is None or not check_source(answer, reference["file"], text):
            return False
        if not _source_location_is_cited(answer, reference):
            return False
    return True


def score_answer(
    question: Question,
    answer: Answer,
    sources: list[material.Source],
    inherited_texts: tuple[str, ...] | list[str] = (),
) -> QuestionScore:
    """Score one answer with deterministic content, provenance, and number checks.

    Right-answer scoring measures coverage of important expected terms and expected
    numeric values. It is intentionally lexical: it does not judge paraphrases
    semantically and uses no grader model.
    """
    if answer.question != question["question"]:
        raise ValueError("answer question does not match the question record")
    if not isinstance(answer.text, str):
        raise ValueError("answer text must be a string")
    for name, value in (("first_token", answer.first_token), ("total", answer.total)):
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or value < 0):
            raise ValueError(f"answer {name} must be a finite non-negative number of seconds")
    if answer.total < answer.first_token:
        raise ValueError("answer total time cannot be less than first-token time")

    expected_terms = _content_terms(question["expected"])
    answer_terms = _content_terms(answer.text)
    expected_number_values = {_decimal(value) for value in question["numbers"]}
    expected_units = _expected_number_units(question)
    aliases = _expected_number_aliases(question)
    answer_matches = _number_matches(answer.text)
    answer_tokens = [match.group() for match in answer_matches]
    documents = "\n\n".join(source.text for source in sources)
    supported_context = "\n\n".join([
        documents,
        question["question"],
        *inherited_texts,
    ])
    supported_matches = _number_matches(supported_context)
    supported_tokens = {match.group() for match in supported_matches}
    supported_values = {
        value for token in supported_tokens
        if (value := _number_value(token)) is not None
    }
    for token in supported_tokens:
        supported_values.update(_ambiguous_values(token))

    invented = tuple(dict.fromkeys(
        token for token in answer_tokens
        if token not in supported_tokens
        and _number_value(token) not in supported_values
        and not any(value in supported_values for value in _ambiguous_values(token))
        and _number_value(token) not in expected_number_values
        and not any(value in expected_number_values for value in _ambiguous_values(token))
        and not any(token in aliases.get(value, set()) for value in expected_number_values)
    ))
    expected_numbers_present = all(
        any(_answer_has_number(token, value, aliases) for token in answer_tokens)
        for value in expected_number_values
    )
    expected_units_match = all(
        any(
            _answer_has_number(match.group(), value, aliases)
            and _unit_for_number(answer.text, match) == unit
            for match in answer_matches
        )
        for value, unit in expected_units.items()
    )
    right_answer = (
        expected_terms.issubset(answer_terms)
        and expected_numbers_present
        and expected_units_match
        and not _has_contradictory_negation(question, answer.text)
        and not _has_comparative_expected_value(question, answer.text)
        if expected_terms else
        expected_numbers_present
        and expected_units_match
        and not _has_contradictory_negation(question, answer.text)
        and not _has_comparative_expected_value(question, answer.text)
    )

    not_in_docs = (
        (
            check_not_in_document(answer.text)
            or _NOT_IN_DOCUMENT_MULTILINGUAL.search(answer.text) is not None
        ) and not invented
        if question["kind"] == "not_in_docs" else None
    )
    if question["kind"] == "not_in_docs":
        right_answer = bool(not_in_docs)
    conflict_flagged = (
        _conflict_is_flagged(question, answer.text, aliases)
        if question["kind"] == "conflict" else None
    )
    return QuestionScore(
        question["question"], question["kind"], answer.text, right_answer,
        _source_is_correct(question, answer.text, sources), invented,
        not_in_docs, conflict_flagged, float(answer.first_token), float(answer.total),
    )


def score_answers(fixture: PrecisionFixture, answers: list[Answer]) -> list[QuestionScore]:
    """Score answers in fixture order; mismatched or incomplete result sets are rejected."""
    if len(answers) != len(fixture.questions):
        raise ValueError("answer count must match question count")
    scores = []
    for index, (question, answer) in enumerate(zip(fixture.questions, answers)):
        if not isinstance(answer, Answer):
            raise TypeError("each result must be an Answer")
        inherited_texts: list[str] = []
        current_index = index
        while (follows := fixture.questions[current_index].get("follows")) is not None:
            matches = [
                parent_index
                for parent_index in range(current_index)
                if fixture.questions[parent_index]["question"] == follows
            ]
            if len(matches) != 1:
                break
            parent_index = matches[0]
            inherited_texts.append(fixture.questions[parent_index]["question"])
            current_index = parent_index
        scores.append(score_answer(question, answer, fixture.sources, tuple(reversed(inherited_texts))))
    return scores


def aggregate_by_kind(scores: list[QuestionScore]) -> dict[str, KindSummary]:
    """Return pass counts and median latencies for every canonical question kind."""
    unknown = {score.kind for score in scores} - set(QUESTION_KINDS)
    if unknown:
        raise ValueError(f"unknown question kinds in scores: {', '.join(sorted(unknown))}")

    summaries = {}
    for kind in QUESTION_KINDS:
        group = [score for score in scores if score.kind == kind]
        source_scored = [score for score in group if score.right_source is not None]
        not_in_docs_scored = [score for score in group if score.not_in_docs is not None]
        conflicts_scored = [score for score in group if score.conflict_flagged is not None]
        summaries[kind] = KindSummary(
            kind, len(group),
            sum(score.right_answer for score in group),
            sum(score.right_source is True for score in source_scored), len(source_scored),
            sum(score.numbers_supported for score in group),
            sum(score.not_in_docs is True for score in not_in_docs_scored), len(not_in_docs_scored),
            sum(score.conflict_flagged is True for score in conflicts_scored), len(conflicts_scored),
            median([score.first_token for score in group]) if group else None,
            median([score.total for score in group]) if group else None,
        )
    return summaries


def report(scores: list[QuestionScore]) -> bool:
    """Print per-kind results and return whether every scored check passed."""
    if not scores:
        print("No questions were evaluated.")
        return False

    summaries = aggregate_by_kind(scores)
    all_passed = True
    print(f"Precision evaluation: {len(scores)} question(s)")
    for kind in QUESTION_KINDS:
        summary = summaries[kind]
        print(f"\n{kind} ({summary.count} question(s))")
        print(f"  Right answer: {summary.right_answer_passed}/{summary.count}")
        all_passed &= summary.right_answer_passed == summary.count
        if summary.right_source_scored:
            print(
                f"  Right source: {summary.right_source_passed}/"
                f"{summary.right_source_scored}"
            )
            all_passed &= summary.right_source_passed == summary.right_source_scored
        else:
            print("  Right source: N/A")
        print(f"  No invented numbers: {summary.numbers_supported_passed}/{summary.count}")
        all_passed &= summary.numbers_supported_passed == summary.count
        if summary.not_in_docs_scored:
            print(
                f"  Correct not-in-docs: {summary.not_in_docs_passed}/"
                f"{summary.not_in_docs_scored}"
            )
            all_passed &= summary.not_in_docs_passed == summary.not_in_docs_scored
        else:
            print("  Correct not-in-docs: N/A")
        if summary.conflicts_scored:
            print(
                f"  Conflicts detected: {summary.conflicts_flagged_passed}/"
                f"{summary.conflicts_scored}"
            )
            all_passed &= summary.conflicts_flagged_passed == summary.conflicts_scored
        else:
            print("  Conflicts detected: N/A")
        first_token = (
            f"{summary.first_token_median:.3f} s"
            if summary.first_token_median is not None else "N/A"
        )
        total = f"{summary.total_median:.3f} s" if summary.total_median is not None else "N/A"
        print(f"  Time to first text (median): {first_token}")
        print(f"  Full-answer latency (median): {total}")
    print("\nALL CHECKS PASSED" if all_passed else "\nSOME CHECKS FAILED")
    return all_passed


def main(argv: list[str] | None = None) -> int:
    """Run the precision evaluation using the selected provider and model."""
    parser = argparse.ArgumentParser(description="Evaluate answer precision against call material")
    parser.add_argument(
        "--provider",
        choices=[provider.id for provider in providers.PROVIDERS],
        default=providers.DEFAULT,
        help=f"the AI service (default: {providers.DEFAULT})",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"answer model (default for {providers.DEFAULT}: {ANSWER_MODEL})",
    )
    args = parser.parse_args(argv)

    service = providers.provider(args.provider)
    model = args.model or (ANSWER_MODEL if service.id == "anthropic" else None)
    if not model:
        parser.error(f"--model is required for {service.id} (for example gemma3:12b on ollama)")

    key = providers.api_key(service.id)[0]
    if service.key_required and not key:
        parser.error(
            f"no {service.name} key: set {' or '.join(service.env)}, "
            "or save one on the app's setup screen"
        )

    try:
        fixture = load_fixture()
        if not fixture.questions:
            raise ValueError("precision fixture contains no questions")
        copilot = build_copilot(service, key, model, fixture.prompt)
        answers = answer_questions(copilot, fixture.questions)
        scores = score_answers(fixture, answers)
        if not scores:
            raise ValueError("precision evaluation produced no results")
        passed = report(scores)
    except Exception as error:
        print(f"Precision evaluation failed: {error}", file=sys.stderr)
        return 1

    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
