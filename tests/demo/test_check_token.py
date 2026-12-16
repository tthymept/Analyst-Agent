"""The token check (Phase 4 step 1) must pass only a token that reaches the model and nothing else. No network."""

from analyst_agent.demo.check_token import run_checks


class Refused(Exception):
    pass


def refuse():
    raise Refused("Provided access token does not have required scopes: sql")


def is_refusal(e: Exception) -> bool:
    return isinstance(e, Refused)


def test_model_only_token_passes():
    results = run_checks(lambda: "OK", {"run SQL": refuse, "list jobs": refuse}, is_refusal)
    assert all(ok for _, ok, _ in results) and len(results) == 3


def test_a_token_that_can_read_data_fails():
    results = run_checks(lambda: "OK", {"run SQL": lambda: [[1]], "list jobs": refuse}, is_refusal)
    assert ("run SQL", False, "ALLOWED") in results


def test_a_token_that_cannot_reach_the_model_fails():
    results = run_checks(refuse, {"run SQL": refuse}, is_refusal)
    assert results[0][:2] == ("ask the model", False)


def test_errors_never_carry_the_workspace_url():
    def denied():
        raise Refused("Provided access token does not have required scopes: model-serving [ReqId: 1]. "
                      "Config: host=https://dbc-example.cloud.databricks.com, account_id=abc")
    what = run_checks(denied, {}, is_refusal)[0][2]
    assert "required scopes: model-serving" in what and "host=" not in what and "dbc-" not in what


def test_failing_for_another_reason_is_not_a_pass():
    # a timeout or typo isn't proof the token is limited
    results = run_checks(lambda: "OK", {"run SQL": lambda: 1 / 0}, is_refusal)
    assert results[1][1] is False and "another reason" in results[1][2]
