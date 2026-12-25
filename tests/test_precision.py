import sys
from pathlib import Path
from types import ModuleType

import pytest

try:
    __import__("anthropic")
except ModuleNotFoundError as error:
    if error.name != "anthropic":
        raise
    sys.modules["anthropic"] = ModuleType("anthropic")

from copilot import material
from copilot import providers
from copilot.answer import Answer
from evals import precision
from evals.precision import (
    PrecisionFixture,
    QuestionScore,
    aggregate_by_kind,
    answer_questions,
    collect_answer,
    load_fixture,
    score_answer,
    score_answers,
)
from evals.precision_schema import Question

PRECISION_STUB_DIR = Path(__file__).parent / "fixtures" / "precision_stub"


class FakeCopilot:
    def __init__(self, prompt: str = "", parts: list[object] | None = None):
        self.prompt = prompt
        self.parts = parts
        self.history: list[tuple[str, str]] = []
        self.contexts: list[tuple[str, list[tuple[str, str]]]] = []
        self.yielded: list[Answer] = []
        self.remembered: list[tuple[str, str]] = []
        self.finished: list[str] = []

    def answer(self, question: str):
        self.contexts.append((question, list(self.history)))
        answer = Answer(question, f"Answer: {question}", 0.0, 0.0)
        self.yielded.append(answer)
        for part in self.parts if self.parts is not None else ("Answer: ", answer):
            yield part
        self.finished.append(question)

    def remember(self, question: str, answer: str) -> None:
        self.remembered.append((question, answer))
        self.history = (self.history + [(question, answer)])[-3:]


def score_fixture_answer(fixture, question_index, text, first_token=0.2, total=0.7):
    question = fixture.questions[question_index]
    answer = Answer(question["question"], text, first_token, total)
    return score_answer(question, answer, fixture.sources)


def test_load_fixture_validates_questions_and_builds_prompt_from_documents():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)

    assert len(fixture.sources) == 3
    assert len(fixture.questions) == 10
    assert {question["kind"] for question in fixture.questions} == {
        "lookup", "calculation", "not_in_docs", "conflict", "follow_up", "near_miss",
    }
    for source in fixture.sources:
        assert f'<source name="{source.name}" kind="{source.kind}">' in fixture.prompt
    assert precision.FIXTURE_DIR == Path(precision.__file__).parent / "fixtures" / "precision"


def test_collect_answer_consumes_stream_and_returns_final_answer():
    copilot = FakeCopilot()

    answer = collect_answer(copilot, "What is the answer?")

    assert answer is copilot.yielded[0]
    assert copilot.finished == ["What is the answer?"]


def test_collect_answer_rejects_invalid_chunk_type():
    copilot = FakeCopilot(parts=[123])

    with pytest.raises(TypeError, match="not text or an Answer"):
        collect_answer(copilot, "What is the answer?")


def test_collect_answer_rejects_answer_for_another_question():
    other_answer = Answer("A different question", "Answer", 0.0, 0.0)
    copilot = FakeCopilot(parts=[other_answer])

    with pytest.raises(RuntimeError, match="different question"):
        collect_answer(copilot, "What is the answer?")


def test_collect_answer_rejects_multiple_final_answers():
    first = Answer("What is the answer?", "First", 0.0, 0.0)
    second = Answer("What is the answer?", "Second", 0.0, 0.0)
    copilot = FakeCopilot(parts=[first, second])

    with pytest.raises(RuntimeError, match="more than one Answer"):
        collect_answer(copilot, "What is the answer?")


def test_collect_answer_rejects_chunks_after_final_answer():
    final = Answer("What is the answer?", "Answer", 0.0, 0.0)
    copilot = FakeCopilot(parts=[final, "late chunk"])

    with pytest.raises(RuntimeError, match="after its final Answer"):
        collect_answer(copilot, "What is the answer?")


def test_collect_answer_rejects_stream_without_final_answer():
    copilot = FakeCopilot(parts=["partial text"])

    with pytest.raises(RuntimeError, match="did not yield a final Answer"):
        collect_answer(copilot, "What is the answer?")


def test_answer_questions_isolates_independent_questions_and_restores_only_follow_up_ancestry():
    first = Question(
        question="What is the annual price?",
        expected="€450.",
        numbers=[450],
        source=[],
        kind="lookup",
        follows=None,
    )
    second = Question(
        question="What is the cost for 50 seats?",
        expected="€22,500.",
        numbers=[22500],
        source=[],
        kind="calculation",
        follows=None,
    )
    third = Question(
        question="What is that per month?",
        expected="€1,875.",
        numbers=[1875],
        source=[],
        kind="follow_up",
        follows=second["question"],
    )
    unrelated = Question(
        question="What export format is included?",
        expected="CSV.",
        numbers=[],
        source=[],
        kind="lookup",
        follows=None,
    )
    later_follow_up = Question(
        question="What if there were half as many seats?",
        expected="€937.50 per month.",
        numbers=[937.5],
        source=[],
        kind="follow_up",
        follows=third["question"],
    )
    questions = [first, second, third, unrelated, later_follow_up]
    copilot = FakeCopilot()

    answers = answer_questions(copilot, questions)

    first_answer, second_answer, third_answer = answers[:3]
    assert [context for _, context in copilot.contexts] == [
        [],
        [],
        [(second["question"], second_answer.text)],
        [],
        [
            (second["question"], second_answer.text),
            (third["question"], third_answer.text),
        ],
    ]
    assert answers == copilot.yielded
    assert copilot.finished == [question["question"] for question in questions]
    assert copilot.remembered == [
        (answer.question, answer.text) for answer in answers
    ]


def test_factual_coverage_passes_expected_terms_and_fails_missing_terms_or_numbers():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    correct = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat [northstar-pricing.md].",
    )
    missing_term = score_fixture_answer(
        fixture, 0,
        "The Standard subscription costs €450 per seat [northstar-pricing.md].",
    )
    missing_number = score_fixture_answer(
        fixture, 0,
        "The annual list price is €400 per Standard seat [northstar-pricing.md].",
    )

    assert correct.right_answer is True
    assert missing_term.right_answer is False
    assert missing_number.right_answer is False


def test_factual_coverage_rejects_explicit_contradictions_but_preserves_absence_claims():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    contradiction = score_fixture_answer(
        fixture, 0,
        "The annual list price is not €450 per Standard seat [northstar-pricing.md].",
    )
    absence = score_fixture_answer(
        fixture, 4, "The documents do not specify a warranty period.",
    )

    assert contradiction.right_answer is False
    assert absence.right_answer is True


@pytest.mark.parametrize("comparison", ["below", "less than", "under"])
def test_factual_coverage_rejects_comparative_prices_but_not_unrelated_comparisons(comparison):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    comparative = score_fixture_answer(
        fixture, 0,
        f"The annual list price is {comparison} €450 per Standard seat [northstar-pricing.md].",
    )
    unrelated = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat, which is under the competitor's price "
        "[northstar-pricing.md].",
    )

    assert comparative.right_answer is False
    assert unrelated.right_answer is True


def test_unrelated_negative_detail_does_not_contradict_the_expected_price():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)

    score = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat, and no shipping fees apply "
        "[northstar-pricing.md].",
    )

    assert score.right_answer is True


def test_explicit_units_must_match_expected_units_but_unspecified_units_are_not_enforced():
    question = Question(
        question="What discount applies?",
        expected="The discount is 20%.",
        numbers=[20],
        source=[],
        kind="lookup",
        follows=None,
    )
    percent_answer = Answer(question["question"], "The discount is 20%.", 0.1, 0.2)
    currency_answer = Answer(question["question"], "The discount is 20 dollars.", 0.1, 0.2)

    assert score_answer(question, percent_answer, []).right_answer is True
    assert score_answer(question, currency_answer, []).right_answer is False

    question_without_unit = Question(
        question=question["question"],
        expected="The discount is 20.",
        numbers=[20],
        source=[],
        kind="lookup",
        follows=None,
    )
    assert score_answer(question_without_unit, currency_answer, []).right_answer is True


def test_currency_units_are_checked_and_locale_separators_are_normalized_conservatively():
    question = Question(
        question="What is the amount?",
        expected="The amount is €1.234,56.",
        numbers=[1234.56],
        source=[],
        kind="lookup",
        follows=None,
    )
    equivalent_locale = Answer(
        question["question"], "The amount is 1,234.56 EUR.", 0.1, 0.2,
    )
    wrong_currency = Answer(
        question["question"], "The amount is $1,234.56.", 0.1, 0.2,
    )

    assert score_answer(question, equivalent_locale, []).right_answer is True
    assert score_answer(question, wrong_currency, []).right_answer is False


def test_percent_word_and_symbol_are_equivalent_units():
    question = Question(
        question="What discount applies?",
        expected="The discount is 20 percent.",
        numbers=[20],
        source=[],
        kind="lookup",
        follows=None,
    )
    answer = Answer(question["question"], "The discount is 20%.", 0.1, 0.2)

    assert score_answer(question, answer, []).right_answer is True


def test_unit_words_away_from_numbers_remain_factual_terms():
    question = Question(
        question="What does the Day plan offer?",
        expected="The Day plan offers a 20 percent discount.",
        numbers=[20],
        source=[],
        kind="lookup",
        follows=None,
    )
    answer = Answer(question["question"], "The plan offers a 20% discount.", 0.1, 0.2)

    assert score_answer(question, answer, []).right_answer is False


def test_duration_units_distinguish_calendar_days_from_business_days():
    question = Question(
        question="What is the retention period?",
        expected="The retention period is 10 days.",
        numbers=[10],
        source=[],
        kind="lookup",
        follows=None,
    )
    answer = Answer(
        question["question"], "The retention period is 10 business days.", 0.1, 0.2,
    )

    assert score_answer(question, answer, []).right_answer is False


def test_right_source_uses_the_declared_document_and_empty_sources_are_not_applicable():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    correct = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat [northstar-pricing.md].",
    )
    incorrect = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat [northstar-product.md].",
    )
    no_source = score_fixture_answer(
        fixture, 4,
        "The documents do not specify a warranty period.",
    )

    assert correct.right_source is True
    assert incorrect.right_source is False
    assert no_source.right_source is None


def test_source_location_must_be_cited_when_the_schema_specifies_one():
    question = Question(
        question="What is the total?",
        expected="The total is 12.",
        numbers=[12],
        source=[{"file": "ledger.xlsx", "sheet": "Pricing", "cell": "B4"}],
        kind="lookup",
        follows=None,
    )
    source = material.Source("ledger.xlsx", "xlsx", "Total is 12.")
    correct = Answer(
        question["question"], "The total is 12 [ledger.xlsx, Pricing, B4].", 0.1, 0.3,
    )
    incorrect = Answer(
        question["question"], "The total is 12 [ledger.xlsx, Pricing, B5].", 0.1, 0.3,
    )
    wrong_sheet = Answer(
        question["question"], "The total is 12 [ledger.xlsx, Pricing-Archive, B4].", 0.1, 0.3,
    )

    assert score_answer(question, correct, [source]).right_source is True
    assert score_answer(question, incorrect, [source]).right_source is False
    assert score_answer(question, wrong_sheet, [source]).right_source is False


def test_source_location_accepts_combined_and_adjacent_split_citation_tags():
    question = Question(
        question="What is the total?",
        expected="The total is 12.",
        numbers=[12],
        source=[{"file": "ledger.xlsx", "page": 4, "sheet": "Pricing", "cell": "B4"}],
        kind="lookup",
        follows=None,
    )
    source = material.Source("ledger.xlsx", "xlsx", "Total is 12.")
    combined = Answer(
        question["question"], "The total is 12 [ledger.xlsx, page 4, Pricing, B4].", 0.1, 0.3,
    )
    split = Answer(
        question["question"],
        "The total is 12 [ledger.xlsx] [page 4] [sheet Pricing] [cell B4].",
        0.1,
        0.3,
    )

    assert score_answer(question, combined, [source]).right_source is True
    assert score_answer(question, split, [source]).right_source is True


def test_split_source_locations_remain_associated_with_their_file():
    question = Question(
        question="What is the total?",
        expected="The total is 12.",
        numbers=[12],
        source=[
            {"file": "ledger.xlsx", "page": 4, "sheet": "Pricing", "cell": "B4"},
            {"file": "backup.xlsx", "page": 2, "sheet": "Summary", "cell": "C2"},
        ],
        kind="lookup",
        follows=None,
    )
    sources = [
        material.Source("ledger.xlsx", "xlsx", "Total is 12."),
        material.Source("backup.xlsx", "xlsx", "Total is 12."),
    ]
    correct = Answer(
        question["question"],
        "The total is 12 [ledger.xlsx] [page 4] [sheet Pricing] [cell B4] "
        "[backup.xlsx] [page 2] [sheet Summary] [cell C2].",
        0.1,
        0.3,
    )
    crossed = Answer(
        question["question"],
        "The total is 12 [ledger.xlsx] [page 2] [sheet Pricing] [cell B4] "
        "[backup.xlsx] [page 4] [sheet Summary] [cell C2].",
        0.1,
        0.3,
    )

    assert score_answer(question, correct, sources).right_source is True
    assert score_answer(question, crossed, sources).right_source is False


def test_numbers_from_documents_and_question_results_are_supported_but_new_numbers_are_invented():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    supported_from_question = score_fixture_answer(
        fixture, 1, "The annual list cost is €22,500 [northstar-pricing.md].",
    )
    invented = score_fixture_answer(
        fixture, 1, "The annual list cost is €22,500, plus €99 in fees [northstar-pricing.md].",
    )

    assert supported_from_question.invented_numbers == ()
    assert invented.invented_numbers == ("99",)
    assert invented.numbers_supported is False


def test_ambiguous_separator_is_not_normalized_to_a_different_supported_value():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)

    score = score_fixture_answer(
        fixture, 1,
        "The annual list cost is 22.500 € [northstar-pricing.md].",
    )

    assert score.invented_numbers == ()
    assert score.right_answer is True


def test_numeric_source_locators_are_excluded_from_invented_number_checks():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)

    score = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat [northstar-pricing.md] [page 99].",
    )

    assert score.invented_numbers == ()


def test_bracketed_numeric_claims_are_checked_while_labeled_page_locators_are_ignored():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)

    score = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat "
        "[northstar-pricing.md] [page 99] [999].",
    )

    assert score.invented_numbers == ("999",)

    appended_number = score_fixture_answer(
        fixture, 0,
        "The annual list price is €450 per Standard seat "
        "[northstar-pricing.md, amount 999].",
    )
    assert appended_number.invented_numbers == ("999",)


def test_not_in_docs_requires_a_deterministic_unavailable_statement():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    correct = score_fixture_answer(
        fixture, 4, "The documents do not specify a warranty period.",
    )
    incorrect = score_fixture_answer(
        fixture, 4, "The warranty lasts 2 years.",
    )

    assert correct.not_in_docs is True
    assert incorrect.not_in_docs is False


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("La durata della garanzia non è indicata nei documenti.", True),
        ("Nei documenti non è riportato un periodo di garanzia.", True),
        ("Nei documenti non solo è indicato il prezzo, ma anche lo sconto.", False),
        ("La garanzia dura due anni.", False),
        ("Die Garantiezeit ist in den Unterlagen nicht angegeben.", True),
        ("Die Garantiezeit ist nicht in den Dokumenten erwähnt.", True),
        ("Die Garantie dauert zwei Jahre.", False),
    ],
)
def test_not_in_docs_supports_italian_and_german(answer, expected):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)

    score = score_fixture_answer(fixture, 4, answer)

    assert score.not_in_docs is expected


def test_not_in_docs_rejects_a_mixed_unavailable_claim_and_unsupported_value():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    mixed = score_fixture_answer(
        fixture, 4,
        "The documents do not specify a warranty, but it lasts two years.",
    )

    assert mixed.not_in_docs is False

    unsupported_price = score_fixture_answer(
        fixture, 4,
        "The documents do not specify an annual price, but it is €999,999.",
    )
    assert unsupported_price.not_in_docs is False


def test_conflict_requires_both_values_and_a_current_cue_for_the_expected_current_value():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    question = fixture.questions[5]
    sources = " [northstar-product.md] [northstar-proposal.md]"
    correct = score_fixture_answer(fixture, 5, question["expected"] + sources)
    associated = score_fixture_answer(
        fixture, 5,
        "The current onboarding policy is 10 business days, replacing the older 5-day policy."
        + sources,
    )
    unrelated_cue = score_fixture_answer(
        fixture, 5,
        "The current support tier is Gold. Onboarding takes 10 business days, "
        "while the older statement says 5 business days." + sources,
    )
    repeated_value_unrelated_cue = score_fixture_answer(
        fixture, 5,
        "The current support tier is 10, and the onboarding period is 10 business days, "
        "while the older statement says 5 business days." + sources,
    )
    wrong_unit_unrelated_cue = score_fixture_answer(
        fixture, 5,
        "The current onboarding allocation is 10 seats; the onboarding period is 10 business "
        "days, while the older statement says 5-business-day." + sources,
    )
    no_current_cue = score_fixture_answer(
        fixture, 5, "Onboarding is 10 business days, while it was 5 business days." + sources,
    )
    wrong_current_value = score_fixture_answer(
        fixture, 5,
        "The current policy is 5 business days, replacing the earlier 10 business days." + sources,
    )
    missing_old_value = score_fixture_answer(
        fixture, 5, "The current policy is 10 business days." + sources,
    )

    assert correct.conflict_flagged is True
    assert associated.conflict_flagged is True
    assert unrelated_cue.conflict_flagged is False
    assert repeated_value_unrelated_cue.conflict_flagged is False
    assert wrong_unit_unrelated_cue.conflict_flagged is False
    assert no_current_cue.conflict_flagged is False
    assert wrong_current_value.conflict_flagged is False
    assert missing_old_value.conflict_flagged is False


@pytest.mark.parametrize(
    ("question_text", "expected", "valid_answer", "no_current_cue", "old_as_current"),
    [
        (
            "Qual è la regola attuale per i giorni di onboarding?",
            "La regola attuale prevede 10 giorni; sostituisce la precedente regola di 5 giorni.",
            "La regola aggiornata prevede 10 giorni; sostituisce la precedente regola di 5 giorni.",
            "La regola prevede 10 giorni; in passato era di 5 giorni.",
            "La regola precedente prevedeva 10 giorni; la regola attuale prevede 5 giorni.",
        ),
        (
            "Welche Onboarding-Regel gilt aktuell?",
            "Die aktuell gültige Onboarding-Regel beträgt 10 Tage; sie ersetzt die frühere Regel mit 5 Tagen.",
            "Die neueste Onboarding-Regel beträgt 10 Tage; sie ersetzt die frühere Regel mit 5 Tagen.",
            "Die Onboarding-Regel beträgt 10 Tage; früher waren es 5 Tage.",
            "Die frühere Regel galt 10 Tage; die aktuell gültige Regel beträgt 5 Tage.",
        ),
    ],
)
def test_conflict_detection_supports_italian_and_german(
    question_text, expected, valid_answer, no_current_cue, old_as_current,
):
    question: Question = {
        "question": question_text,
        "expected": expected,
        "numbers": [10, 5],
        "source": [],
        "kind": "conflict",
        "follows": None,
    }

    def score(text):
        return score_answer(question, Answer(question_text, text, 0.1, 0.3), [])

    assert score(valid_answer).conflict_flagged is True
    assert score(no_current_cue).conflict_flagged is False
    assert score(old_as_current).conflict_flagged is False


def test_scores_preserve_answer_latency_and_aggregate_by_kind():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    answers = [
        Answer(
            question["question"],
            question["expected"] + "".join(f" [{source['file']}]" for source in question["source"]),
            0.1 + index,
            0.5 + index,
        )
        for index, question in enumerate(fixture.questions)
    ]

    scores = score_answers(fixture, answers)
    summaries = aggregate_by_kind(scores)

    assert scores[0].first_token == answers[0].first_token
    assert scores[0].total == answers[0].total
    assert summaries["lookup"].count == 3
    assert summaries["lookup"].right_answer_passed == 3
    assert summaries["lookup"].right_source_passed == 3
    assert summaries["lookup"].first_token_median == 7.1
    assert summaries["lookup"].total_median == 7.5
    assert summaries["not_in_docs"].not_in_docs_passed == 1
    assert summaries["not_in_docs"].right_source_scored == 0
    assert summaries["conflict"].conflicts_flagged_passed == 1


def test_empty_results_have_zero_counts_and_unavailable_metrics_for_every_kind():
    summaries = aggregate_by_kind([])

    assert set(summaries) == {"lookup", "calculation", "not_in_docs", "conflict", "follow_up", "near_miss"}
    assert all(summary.count == 0 for summary in summaries.values())
    assert all(summary.first_token_median is None for summary in summaries.values())
    assert all(summary.total_median is None for summary in summaries.values())


def test_precision_report_empty_input_does_not_report_all_checks_passed(capsys):
    assert precision.report([]) is False
    output = capsys.readouterr().out

    assert "No questions were evaluated." in output
    assert "ALL CHECKS PASSED" not in output


def test_score_answers_rejects_mismatched_counts_and_question_order():
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    answers = [
        Answer(question["question"], question["expected"], 0.1, 0.3)
        for question in fixture.questions
    ]

    with pytest.raises(ValueError, match="answer count"):
        score_answers(fixture, answers[:-1])

    answers[0] = Answer("different question", "answer", 0.1, 0.3)
    with pytest.raises(ValueError, match="does not match"):
        score_answers(fixture, answers)


@pytest.mark.parametrize(
    ("first_token", "total"),
    [
        (None, 0.3),
        (0.1, None),
        ("0.1", 0.3),
        (True, 0.3),
        (-0.1, 0.3),
        (0.4, 0.3),
        (0.1, float("nan")),
    ],
)
def test_score_answer_rejects_missing_or_invalid_timing_fields(first_token, total):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    question = fixture.questions[0]
    answer = Answer(question["question"], question["expected"], first_token, total)

    with pytest.raises(ValueError):
        score_answer(question, answer, fixture.sources)


def cli_score(
    kind: str,
    *,
    right_answer: bool = True,
    right_source: bool | None = None,
    invented_numbers: tuple[str, ...] = (),
    not_in_docs: bool | None = None,
    conflict_flagged: bool | None = None,
) -> QuestionScore:
    return QuestionScore(
        f"Question for {kind}",
        kind,
        "Example answer",
        right_answer,
        right_source,
        invented_numbers,
        not_in_docs,
        conflict_flagged,
        0.125,
        0.75,
    )


def stub_precision_cli(monkeypatch, fixture, scores):
    calls = {}
    fake_copilot = object()

    monkeypatch.setattr(precision, "load_fixture", lambda: fixture)
    monkeypatch.setattr(
        providers,
        "api_key",
        lambda provider_id: (
            (None, "") if not providers.provider(provider_id).key_required
            else ("test-api-key", "test environment")
        ),
    )

    def build(service, key, model, prompt):
        calls["build"] = (service, key, model, prompt)
        return fake_copilot

    def answer(copilot, questions):
        calls["answer"] = (copilot, questions)
        return ["fake answer"]

    def score(loaded_fixture, answers):
        calls["score"] = (loaded_fixture, answers)
        return scores

    monkeypatch.setattr(precision, "build_copilot", build)
    monkeypatch.setattr(precision, "answer_questions", answer)
    monkeypatch.setattr(precision, "score_answers", score)
    return calls, fake_copilot


def test_precision_cli_uses_provider_and_model_defaults(monkeypatch, capsys):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    scores = [cli_score("lookup", right_source=True)]
    calls, fake_copilot = stub_precision_cli(monkeypatch, fixture, scores)

    assert precision.main([]) == 0

    service, key, model, prompt = calls["build"]
    assert service.id == providers.DEFAULT
    assert key == "test-api-key"
    assert model == precision.ANSWER_MODEL
    assert prompt == fixture.prompt
    assert calls["answer"] == (fake_copilot, fixture.questions)
    assert calls["score"] == (fixture, ["fake answer"])
    assert "Precision evaluation: 1 question(s)" in capsys.readouterr().out


def test_precision_cli_forwards_selected_provider_and_model(monkeypatch):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    calls, _ = stub_precision_cli(monkeypatch, fixture, [cli_score("lookup")])

    assert precision.main(["--provider", "ollama", "--model", "llama-test"]) == 0

    service, key, model, _ = calls["build"]
    assert service.id == "ollama"
    assert key is None
    assert model == "llama-test"


def test_precision_cli_reports_metrics_na_values_and_failed_check_status(monkeypatch, capsys):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    scores = [
        cli_score("lookup", right_source=True),
        cli_score("not_in_docs", right_source=None, not_in_docs=True),
        cli_score("conflict", right_source=False, conflict_flagged=False),
    ]
    stub_precision_cli(monkeypatch, fixture, scores)

    assert precision.main(["--provider", "ollama", "--model", "local-model"]) == 1
    output = capsys.readouterr().out

    assert "lookup (1 question(s))" in output
    assert "Right answer: 1/1" in output
    assert "Right source: 1/1" in output
    assert "No invented numbers: 1/1" in output
    assert "Correct not-in-docs: 1/1" in output
    assert "Conflicts detected: 0/1" in output
    assert "Time to first text (median): 0.125 s" in output
    assert "Full-answer latency (median): 0.750 s" in output
    assert "Right source: N/A" in output
    assert "Correct not-in-docs: N/A" in output
    assert "Conflicts detected: N/A" in output
    assert "SOME CHECKS FAILED" in output


def test_precision_cli_rejects_invalid_provider_and_missing_model(monkeypatch, capsys):
    with pytest.raises(SystemExit) as invalid_provider:
        precision.main(["--provider", "unknown"])
    assert invalid_provider.value.code == 2
    assert "invalid choice" in capsys.readouterr().err

    with pytest.raises(SystemExit) as missing_model:
        precision.main(["--provider", "ollama"])
    assert missing_model.value.code == 2
    assert "--model is required" in capsys.readouterr().err


def test_precision_cli_rejects_provider_configuration_without_required_key(monkeypatch, capsys):
    monkeypatch.setattr(providers, "api_key", lambda provider_id: (None, ""))

    with pytest.raises(SystemExit) as missing_key:
        precision.main(["--provider", "anthropic"])

    assert missing_key.value.code == 2
    assert "no Anthropic" in capsys.readouterr().err


def test_precision_cli_returns_nonzero_for_empty_fixture(monkeypatch, capsys):
    fixture = PrecisionFixture([], "", [])
    calls, _ = stub_precision_cli(monkeypatch, fixture, [])

    assert precision.main(["--provider", "ollama", "--model", "local-model"]) == 1
    assert "precision fixture contains no questions" in capsys.readouterr().err
    assert "build" not in calls


def test_precision_cli_returns_nonzero_with_useful_message_on_evaluation_failure(monkeypatch, capsys):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    calls, _ = stub_precision_cli(monkeypatch, fixture, [])

    def fail_answer(copilot, questions):
        raise RuntimeError("fake evaluation failure")

    monkeypatch.setattr(precision, "answer_questions", fail_answer)

    assert precision.main(["--provider", "ollama", "--model", "local-model"]) == 1
    assert "Precision evaluation failed: fake evaluation failure" in capsys.readouterr().err


def test_precision_cli_catches_report_generation_failures(monkeypatch, capsys):
    fixture = load_fixture(fixture_dir=PRECISION_STUB_DIR)
    stub_precision_cli(monkeypatch, fixture, [cli_score("lookup", right_source=True)])

    def fail_report(scores):
        raise RuntimeError("fake report failure")

    monkeypatch.setattr(precision, "report", fail_report)

    assert precision.main(["--provider", "ollama", "--model", "local-model"]) == 1
    assert "Precision evaluation failed: fake report failure" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("question_text", "expected_text", "numbers", "answer_text"),
    [
        (
            "What is the current standard rate?",
            "As of 2026-03-01, the current standard rate is 145 EUR, replacing the 2025 rate of 120 EUR.",
            [120, 145],
            "The current standard rate is 145 EUR, which replaced the old 120 EUR rate [policy.md].",
        ),
        (
            "What is the current annual fee?",
            "Effective 15 January 2026, the updated annual fee is 2400 EUR (up 20% from 2000 EUR in 2024).",
            [2000, 2400],
            "The updated annual fee is 2400 EUR, superseding the previous 2000 EUR fee [fees.md].",
        ),
        (
            "What is the current minimum order quantity?",
            "From 2026-02-10, the latest minimum order is 500 units, superseding the 2024 minimum of 250 units.",
            [250, 500],
            "The latest minimum order is 500 units, replacing 250 units [terms.md].",
        ),
        (
            "What is the current discount cap?",
            "Updated on 01/04/2026: the current discount cap is 15%, replacing the 2025 cap of 10%.",
            [10, 15],
            "The current discount cap is 15%, which replaces the prior 10% cap [pricing.md].",
        ),
        (
            "What is the current retainer?",
            "In 2025 the retainer was 3000 EUR; as of 2026-05-01 the current retainer is 3500 EUR for 12 months.",
            [3000, 3500],
            "The current retainer is 3500 EUR, superseding 3000 EUR [contract.md].",
        ),
    ],
)
def test_conflict_detection_handles_dates_and_multiple_numbers_in_expected(
    question_text,
    expected_text,
    numbers,
    answer_text,
):
    question = {
        "question": question_text,
        "kind": "conflict",
        "expected": expected_text,
        "numbers": numbers,
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="policy.md", kind="markdown", text="policy text")]
    score = precision.score_answer(question, precision.Answer(question_text, answer_text, 0.1, 0.2), sources)
    assert score.conflict_flagged is True


@pytest.mark.parametrize(
    "ambiguous_answer",
    [
        "The documents mention both 120 EUR and 145 EUR for the standard rate [policy.md].",
        "One section lists 120 EUR and another lists 145 EUR [policy.md].",
    ],
)
def test_conflict_detection_rejects_answers_that_do_not_identify_current_value(ambiguous_answer):
    question = {
        "question": "What is the current standard rate?",
        "kind": "conflict",
        "expected": "As of 2026-03-01, the current standard rate is 145 EUR, replacing the 2025 rate of 120 EUR.",
        "numbers": [120, 145],
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="policy.md", kind="markdown", text="120 EUR 145 EUR")]
    score = precision.score_answer(question, precision.Answer(question["question"], ambiguous_answer, 0.1, 0.2), sources)
    assert score.conflict_flagged is False


@pytest.mark.parametrize(
    ("question_text", "answer_text"),
    [
        (
            "If the SLA is 98.7%, does it meet the 99% target?",
            "At 98.7%, it does not meet the 99% target [sla.md].",
        ),
        (
            "If uptime is 98.5%, is that below the 99% threshold?",
            "Yes, 98.5% is below the 99% threshold [sla.md].",
        ),
        (
            "For an order of 10,000 units, which tier applies?",
            "For 10,000 units, the enterprise tier applies [sla.md].",
        ),
    ],
)
def test_question_supplied_numbers_are_not_counted_as_invented(question_text, answer_text):
    question = {
        "question": question_text,
        "kind": "lookup",
        "expected": "",
        "numbers": [],
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="sla.md", kind="markdown", text="The target is 99% and enterprise tier applies.")]
    score = precision.score_answer(question, precision.Answer(question_text, answer_text, 0.1, 0.2), sources)
    assert score.invented_numbers == ()
    assert score.numbers_supported is True


def test_inherited_followup_numbers_are_not_counted_as_invented():
    q1 = {
        "question": "Assume a baseline of 80 seats.",
        "kind": "lookup",
        "expected": "",
        "numbers": [],
        "source": [],
        "follows": None,
    }
    q2 = {
        "question": "What is the total cost for that baseline?",
        "kind": "followup",
        "expected": "",
        "numbers": [],
        "source": [],
        "follows": "Assume a baseline of 80 seats.",
    }
    fixture = precision.PrecisionFixture(
        prompt="",
        sources=[material.Source(name="pricing.md", kind="markdown", text="Each seat costs 10 EUR.")],
        questions=[q1, q2],
    )
    answers = [
        precision.Answer(q1["question"], "Understood, 80 seats [pricing.md].", 0.1, 0.2),
        precision.Answer(q2["question"], "For 80 seats at 10 EUR each, the total is 800 EUR [pricing.md].", 0.1, 0.2),
    ]
    scores = precision.score_answers(fixture, answers)
    assert scores[1].invented_numbers == ("800",) or "80" not in scores[1].invented_numbers
    assert "80" not in scores[1].invented_numbers


def test_genuinely_fabricated_number_still_fails():
    question = {
        "question": "What is the SLA target?",
        "kind": "lookup",
        "expected": "The SLA target is 99%.",
        "numbers": [99],
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="sla.md", kind="markdown", text="The SLA target is 99%.")]
    score = precision.score_answer(
        question,
        precision.Answer(question["question"], "The SLA target is 99% with a 77.7% fallback [sla.md].", 0.1, 0.2),
        sources,
    )
    assert score.invented_numbers == ("77.7",)
    assert score.numbers_supported is False


@pytest.mark.parametrize(
    "answer_text",
    [
        "I documenti non dicono quale sia la penale di recesso.",
        "Nei documenti non è indicato il termine di consegna.",
        "Il contratto non risulta firmato nei documenti forniti.",
        "Questa informazione non è specificata nei documenti.",
        "The documents do not state the warranty period.",
        "Not mentioned in the provided documents.",
    ],
)
def test_not_in_docs_accepts_canonical_absence_responses_including_non_dicono(answer_text):
    question = {
        "question": "Qual è la penale di recesso?",
        "kind": "not_in_docs",
        "expected": "",
        "numbers": [],
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="doc.md", kind="markdown", text="Prezzo standard.")]
    score = precision.score_answer(question, precision.Answer(question["question"], answer_text, 0.1, 0.2), sources)
    assert score.not_in_docs is True
    assert score.right_answer is True


def test_not_in_docs_avoids_false_positive_on_non_solo_e_indicato():
    question = {
        "question": "Qual è la penale di recesso?",
        "kind": "not_in_docs",
        "expected": "",
        "numbers": [],
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="doc.md", kind="markdown", text="Prezzo e sconto.")]
    answer_text = "Nei documenti non solo è indicato il prezzo, ma anche lo sconto."
    score = precision.score_answer(question, precision.Answer(question["question"], answer_text, 0.1, 0.2), sources)
    assert score.not_in_docs is False
    assert score.right_answer is False


@pytest.mark.parametrize(
    ("question_text", "expected_text", "numbers", "answer_text"),
    [
        (
            "How much notice is required to cancel?",
            "Written notice at least 60 days before the end of the current term.",
            [60],
            "SAY: Written notice of at least 60 days is needed before the term ends. "
            "- The initial term of the agreement is 12 months [§1.1]",
        ),
        (
            "How long is the free trial?",
            "14 days, with up to 10 seats.",
            [14, 10],
            "SAY: The free trial lasts 14 days and includes up to 10 seats. "
            "- Every plan can be tried free for 14 days [terms.txt] "
            "- You can use up to 10 seats during the trial [terms.txt]",
        ),
        (
            "Quanto costa Relay Room Plus con visita in Italia?",
            "EUR 1.140 (IVA esclusa), cioè 1140 euro.",
            [1140],
            "SAY: In Italia la Relay Room Plus con visita costa 1.140 euro. "
            "- La cifra di 1.140 euro è IVA esclusa [product-sheet.docx]",
        ),
        (
            "What do five Relay Room Plus devices with setup visits cost?",
            "EUR 5,700: 5 × (EUR 890 for the device + EUR 250 for the setup visit).",
            [5700],
            "SAY: Five Relay Room Plus devices with setup visits cost 5,700 EUR in total. "
            "- Each Relay Room Plus costs 890 EUR per device [product-sheet.docx] "
            "- Each Relay Room setup visit costs 250 EUR per room [price-list-2026.xlsx]",
        ),
    ],
)
def test_paraphrased_answers_with_correct_values_pass_right_answer(
    question_text,
    expected_text,
    numbers,
    answer_text,
):
    question = {
        "question": question_text,
        "kind": "lookup",
        "expected": expected_text,
        "numbers": numbers,
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="doc.md", kind="markdown", text="60 14 10 1140 5700")]
    score = precision.score_answer(question, precision.Answer(question_text, answer_text, 0.1, 0.2), sources)
    assert score.right_answer is True


@pytest.mark.parametrize(
    ("question_text", "expected_text", "numbers", "bad_answer"),
    [
        (
            "How long is the free trial?",
            "14 days, with up to 10 seats.",
            [14, 10],
            "SAY: The free trial lasts 14 days and includes up to 5 seats [terms.txt].",
        ),
        (
            "What do five Relay Room Plus devices with setup visits cost?",
            "EUR 5,700.",
            [5700],
            "SAY: Five Relay Room Plus devices with setup visits cost 5,000 EUR [product-sheet.docx].",
        ),
        (
            "How much notice is required to cancel?",
            "Written notice at least 60 days before the end of the term.",
            [60],
            "SAY: Notice of 60 days is needed [§1.1].",
        ),
    ],
)
def test_incorrect_values_or_missing_conditions_still_fail(
    question_text,
    expected_text,
    numbers,
    bad_answer,
):
    question = {
        "question": question_text,
        "kind": "lookup",
        "expected": expected_text,
        "numbers": numbers,
        "source": [],
        "follows": None,
    }
    sources = [material.Source(name="doc.md", kind="markdown", text="60 14 10 5700")]
    score = precision.score_answer(question, precision.Answer(question_text, bad_answer, 0.1, 0.2), sources)
    assert score.right_answer is False


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("5,700", None),
        ("5.700", None),
        ("5,700.50", "5700.50"),
        ("5.700,50", "5700.50"),
        ("5700", "5700"),
        ("5.7", "5.7"),
    ],
)
def test_number_value_parses_common_numeric_formats(token, expected):
    from decimal import Decimal

    expected_decimal = Decimal(expected) if expected is not None else None
    assert precision._number_value(token) == expected_decimal


def test_symmetric_lone_three_digit_group_handling():
    # "0,012 EUR" against expected "EUR 0.012": right number, not invented
    q_de = {
        "question": "What is the overage rate?",
        "kind": "lookup",
        "expected": "EUR 0.012 per minute",
        "numbers": [0.012],
        "source": [],
        "follows": None,
    }
    sources_de = [material.Source(name="price.md", kind="markdown", text="Overage is EUR 0.012 per minute.")]
    s_de = precision.score_answer(
        q_de,
        precision.Answer(q_de["question"], "0,012 EUR per minute.", 0.1, 0.2),
        sources_de,
    )
    assert s_de.invented_numbers == ()
    assert s_de.right_answer is True

    # "€5,700" against 5700: still right
    q_en = {
        "question": "What is the total?",
        "kind": "lookup",
        "expected": "EUR 5,700",
        "numbers": [5700],
        "source": [],
        "follows": None,
    }
    sources_en = [material.Source(name="price.md", kind="markdown", text="Total is 5700.")]
    s_en = precision.score_answer(
        q_en,
        precision.Answer(q_en["question"], "€5,700.", 0.1, 0.2),
        sources_en,
    )
    assert s_en.invented_numbers == ()
    assert s_en.right_answer is True

    # "22.050 €" against 22500: still wrong and invented
    q_bad = {
        "question": "What is the annual cost?",
        "kind": "lookup",
        "expected": "EUR 22,500",
        "numbers": [22500],
        "source": [],
        "follows": None,
    }
    sources_bad = [material.Source(name="price.md", kind="markdown", text="Annual cost is EUR 22,500.")]
    s_bad = precision.score_answer(
        q_bad,
        precision.Answer(q_bad["question"], "22.050 €.", 0.1, 0.2),
        sources_bad,
    )
    assert s_bad.invented_numbers == ("22.050",)
    assert s_bad.right_answer is False
