"""Canonical question data for the precision evaluation."""

from __future__ import annotations

import math
from typing import Literal, TypedDict


QuestionKind = Literal[
    "lookup",
    "calculation",
    "not_in_docs",
    "conflict",
    "follow_up",
    "near_miss",
]

QUESTION_KINDS = (
    "lookup",
    "calculation",
    "not_in_docs",
    "conflict",
    "follow_up",
    "near_miss",
)


class _OptionalSourceLocation(TypedDict, total=False):
    page: int
    sheet: str
    cell: str


class Source(_OptionalSourceLocation):
    file: str


class Question(TypedDict):
    question: str
    expected: str
    numbers: list[int | float]
    source: list[Source]
    kind: QuestionKind
    follows: str | None


_REQUIRED_FIELDS = ("question", "expected", "numbers", "source", "kind", "follows")
_SOURCE_LOCATION_FIELDS = ("page", "sheet", "cell")
_QUESTION_FIELDS = frozenset(_REQUIRED_FIELDS)
_SOURCE_FIELDS = frozenset(("file", *_SOURCE_LOCATION_FIELDS))


def _invalid(question_index: int, field: str, reason: str) -> ValueError:
    return ValueError(f"question {question_index}: {field} {reason}")


def _validate_source(source: object, question_index: int, source_index: int) -> None:
    field = f"source[{source_index}]"
    if not isinstance(source, dict):
        raise _invalid(question_index, field, "must be an object")

    filename = source.get("file")
    if not isinstance(filename, str) or not filename.strip():
        raise _invalid(question_index, f"{field}.file", "must be a non-empty string")

    unknown = [name for name in source if name not in _SOURCE_FIELDS]
    if unknown:
        raise _invalid(question_index, field, f"contains unknown properties: {unknown!r}")

    page = source.get("page")
    if "page" in source and (not isinstance(page, int) or isinstance(page, bool) or page <= 0):
        raise _invalid(question_index, f"{field}.page", "must be a positive integer")

    for location in ("sheet", "cell"):
        value = source.get(location)
        if location in source and (not isinstance(value, str) or not value.strip()):
            raise _invalid(question_index, f"{field}.{location}", "must be a non-empty string")


def validate_questions(questions: object) -> None:
    """Validate question records and their ordered follow-up references.

    A non-null ``follows`` value identifies exactly one earlier question by its exact text.
    """
    if not isinstance(questions, list):
        raise ValueError("questions must be an array")

    records: list[dict[str, object]] = []
    question_indexes: dict[str, list[int]] = {}

    for index, item in enumerate(questions):
        if not isinstance(item, dict):
            raise _invalid(index, "record", "must be an object")

        missing = [field for field in _REQUIRED_FIELDS if field not in item]
        if missing:
            raise _invalid(index, ", ".join(missing), "is required")

        unknown = [field for field in item if field not in _QUESTION_FIELDS]
        if unknown:
            raise _invalid(index, "record", f"contains unknown properties: {unknown!r}")

        question = item["question"]
        expected = item["expected"]
        if not isinstance(question, str):
            raise _invalid(index, "question", "must be a string")
        if not isinstance(expected, str):
            raise _invalid(index, "expected", "must be a string")

        kind = item["kind"]
        if not isinstance(kind, str) or kind not in QUESTION_KINDS:
            raise _invalid(index, "kind", f"must be one of {', '.join(QUESTION_KINDS)}")

        numbers = item["numbers"]
        if not isinstance(numbers, list):
            raise _invalid(index, "numbers", "must be an array")
        for number_index, number in enumerate(numbers):
            if (not isinstance(number, (int, float)) or isinstance(number, bool)
                    or isinstance(number, float) and not math.isfinite(number)):
                raise _invalid(index, f"numbers[{number_index}]", "must be a finite number")

        sources = item["source"]
        if not isinstance(sources, list):
            raise _invalid(index, "source", "must be an array")
        for source_index, source in enumerate(sources):
            _validate_source(source, index, source_index)

        follows = item["follows"]
        if follows is not None and not isinstance(follows, str):
            raise _invalid(index, "follows", "must be null or a question string")
        if kind == "follow_up" and follows is None:
            raise _invalid(index, "follows", "is required for follow_up questions")
        if kind != "follow_up" and follows is not None:
            raise _invalid(index, "follows", "is only allowed for follow_up questions")

        records.append(item)
        question_indexes.setdefault(question, []).append(index)

    for index, item in enumerate(records):
        follows = item["follows"]
        if follows is None:
            continue

        question = item["question"]
        if follows == question:
            raise _invalid(index, "follows", "must not reference the question itself")

        matches = [match for match in question_indexes.get(follows, []) if match < index]
        if len(matches) > 1:
            raise _invalid(index, "follows", f"reference is ambiguous: {follows!r}")
        if not matches:
            later_matches = [match for match in question_indexes.get(follows, []) if match > index]
            if later_matches:
                raise _invalid(
                    index, "follows",
                    f"must reference an earlier question, not a forward question: {follows!r}",
                )
            raise _invalid(index, "follows", f"references no question: {follows!r}")
