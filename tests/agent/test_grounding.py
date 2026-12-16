"""Every number in an answer must come from a query result (Phase 4 step 3). Made-up numbers here."""

from analyst_agent.agent.grounding import unsupported_numbers

RESULT = [{"rows": [["2026-03-01", "720.81", "68.66"], ["2026-04-01", "-12.5", "1234.56"]]}]


def test_numbers_copied_from_results_pass():
    text = "You spent S$720.81 in March 2026 (68.66% on food); April was S$1,234.56."
    assert unsupported_numbers(text, RESULT, "How much in March 2026?") == []


def test_rounding_the_way_the_answer_writes_it_passes():
    assert unsupported_numbers("About S$1,235 in April, 68.7% food.", RESULT) == []


def test_a_sign_flipped_in_words_passes():
    assert unsupported_numbers("Paybacks were S$12.50 more than purchases.", RESULT) == []


def test_a_number_the_model_worked_out_itself_is_flagged():
    # 720.81 + 1234.56 = 1955.37: right, but computed by the model, not by SQL
    assert unsupported_numbers("Together S$1,955.37.", RESULT) == ["1,955.37"]


def test_a_made_up_number_is_flagged_and_small_counts_are_not():
    assert unsupported_numbers("Your top 3 items cost S$99.99.", RESULT) == ["99.99"]


def test_dates_in_results_back_years_and_days():
    assert unsupported_numbers("On 1 April 2026 you spent S$1,234.56.", RESULT) == []


def test_a_year_given_as_context_passes_but_not_as_money():
    assert unsupported_numbers("Y1S2 is January–May 2026: S$720.81.", RESULT) == []
    assert unsupported_numbers("You spent S$2025 in total.", RESULT) == ["2025"]


def test_no_results_means_every_amount_is_unsupported():
    assert unsupported_numbers("You spent S$720.81.", []) == ["720.81"]
