import pytest

from analyst_agent.datasets import row_rules, schema


def test_real_keeps_the_old_schema_names():
    assert [schema("real", layer) for layer in ("bronze", "silver", "gold")] == ["bronze", "silver", "gold"]
    assert row_rules("real") is True


def test_demo_gets_its_own_schemas_and_no_row_rules():
    assert [schema("demo", layer) for layer in ("bronze", "silver", "gold")] == [
        "demo_bronze", "demo_silver", "demo_gold"]
    assert row_rules("demo") is False


@pytest.mark.parametrize("dataset, layer", [("Demo", "gold"), ("", "gold"), ("demo", "platinum")])
def test_a_typo_stops_the_job(dataset, layer):
    with pytest.raises(ValueError):
        schema(dataset, layer)
    if layer == "gold":
        with pytest.raises(ValueError):
            row_rules(dataset)
