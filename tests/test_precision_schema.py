import copy

import pytest

from evals.precision_schema import QUESTION_KINDS, validate_questions


EXAMPLE = {
    "question": "What is the annual cost for 50 seats?",
    "expected": "The annual cost is €22,500.",
    "numbers": [22500],
    "source": [{"file": "price-list.xlsx", "sheet": "Pricing", "cell": "B4"}],
    "kind": "calculation",
    "follows": None,
}


def question(**changes):
    return {**EXAMPLE, **changes}


@pytest.mark.parametrize("kind", QUESTION_KINDS)
def test_each_question_kind_is_valid(kind):
    item = question(kind=kind, numbers=[])
    if kind == "follow_up":
        earlier = question(question="How many seats are included?", kind="lookup")
        item["follows"] = earlier["question"]
        questions = [earlier, item]
    else:
        questions = [item]

    validate_questions(questions)


@pytest.mark.parametrize("field", ["question", "expected", "numbers", "source", "kind", "follows"])
def test_required_question_fields_cannot_be_missing(field):
    item = question()
    del item[field]

    with pytest.raises(ValueError, match=field):
        validate_questions([item])


def test_unknown_question_properties_are_rejected():
    item = question(extra="not part of the schema")

    with pytest.raises(ValueError, match="unknown properties"):
        validate_questions([item])


@pytest.mark.parametrize("kind", ["", "other", None, 1])
def test_unknown_or_malformed_question_kinds_are_rejected(kind):
    with pytest.raises(ValueError, match="kind"):
        validate_questions([question(kind=kind)])


@pytest.mark.parametrize("source", ["price-list.xlsx", None, []])
def test_malformed_source_objects_are_rejected(source):
    with pytest.raises(ValueError, match=r"source\[0\]"):
        validate_questions([question(source=[source])])


@pytest.mark.parametrize("filename", ["", "   ", None, 1])
def test_source_requires_a_non_empty_filename(filename):
    with pytest.raises(ValueError, match=r"source\[0\]\.file"):
        validate_questions([question(source=[{"file": filename}])])


def test_unknown_source_properties_are_rejected():
    item = question(source=[{"file": "price-list.xlsx", "row": 4}])

    with pytest.raises(ValueError, match="unknown properties"):
        validate_questions([item])


@pytest.mark.parametrize(
    "location",
    [
        {"page": 0},
        {"page": -1},
        {"page": True},
        {"page": "2"},
        {"sheet": ""},
        {"sheet": "  "},
        {"sheet": 1},
        {"cell": ""},
        {"cell": "  "},
        {"cell": None},
    ],
)
def test_invalid_optional_source_locations_are_rejected(location):
    source = {"file": "price-list.xlsx", **location}

    with pytest.raises(ValueError, match=r"source\[0\]"):
        validate_questions([question(source=[source])])


def test_positive_page_and_non_empty_sheet_and_cell_are_valid():
    item = question(source=[{"file": "price-list.xlsx", "page": 2, "sheet": "Pricing", "cell": "B4"}])

    validate_questions([item])


def test_follow_up_can_reference_one_unique_earlier_question():
    earlier = question(question="How many seats are included?", kind="lookup")
    follow_up = question(
        question="And what does that cost annually?",
        kind="follow_up",
        follows=earlier["question"],
    )

    validate_questions([earlier, follow_up])


def test_follow_up_requires_a_reference():
    with pytest.raises(ValueError, match="follows"):
        validate_questions([question(kind="follow_up")])


def test_follow_up_rejects_non_string_reference():
    earlier = question(question="How many seats are included?", kind="lookup")
    follow_up = question(kind="follow_up", follows=3)

    with pytest.raises(ValueError, match="follows"):
        validate_questions([earlier, follow_up])


def test_independent_question_cannot_reference_another_question():
    earlier = question(question="How many seats are included?", kind="lookup")
    independent = question(follows=earlier["question"])

    with pytest.raises(ValueError, match="only allowed for follow_up"):
        validate_questions([earlier, independent])


def test_follow_up_rejects_dangling_reference():
    with pytest.raises(ValueError, match="references no question"):
        validate_questions([question(kind="follow_up", follows="Not in the list")])


def test_follow_up_rejects_forward_reference():
    follow_up = question(kind="follow_up", follows="What is the seat count?")
    later = question(question="What is the seat count?", kind="lookup")

    with pytest.raises(ValueError, match="earlier question"):
        validate_questions([follow_up, later])


def test_follow_up_rejects_self_reference():
    item = question(kind="follow_up")
    item["follows"] = item["question"]

    with pytest.raises(ValueError, match="itself"):
        validate_questions([item])


def test_follow_up_rejects_ambiguous_reference():
    first = question(question="How many seats are included?", kind="lookup")
    second = question(question="How many seats are included?", kind="lookup")
    follow_up = question(kind="follow_up", follows=first["question"])

    with pytest.raises(ValueError, match="ambiguous"):
        validate_questions([first, second, follow_up])


def test_later_duplicate_does_not_make_unique_earlier_reference_ambiguous():
    earlier = question(question="How many seats are included?", kind="lookup")
    follow_up = question(kind="follow_up", follows=earlier["question"])
    later_duplicate = question(question=earlier["question"], kind="lookup")

    validate_questions([earlier, follow_up, later_duplicate])


def test_empty_numbers_array_is_valid():
    validate_questions([question(numbers=[])])


def test_empty_source_array_is_valid():
    validate_questions([question(source=[])])


@pytest.mark.parametrize("numbers", [None, "22500", 22500, {}])
def test_numbers_must_be_an_array(numbers):
    with pytest.raises(ValueError, match="numbers"):
        validate_questions([question(numbers=numbers)])


@pytest.mark.parametrize("number", [True, False, "22500", None, {}, float("nan"), float("inf")])
def test_numbers_array_rejects_malformed_entries(number):
    with pytest.raises(ValueError, match=r"numbers\[0\]"):
        validate_questions([question(numbers=[number])])


def test_multiple_supported_numeric_results_are_valid():
    item = question(numbers=[22500, 1875, 1.5])

    validate_questions([item])


def test_validator_does_not_mutate_question_records():
    questions = [question(numbers=[])]
    original = copy.deepcopy(questions)

    validate_questions(questions)

    assert questions == original
