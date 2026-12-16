"""The two datasets the pipeline builds from the same code (Phase 3 step 11c).

  real  my own sheet         -> bronze, silver, gold
  demo  the synthetic sheet  -> demo_bronze, demo_silver, demo_gold

Separate schemas in the same catalog, so the two never share a table. The job gets the dataset as a
parameter; the notebooks and the ingest ask this module for the schema names.
"""

PREFIX = {"real": "", "demo": "demo_"}


def schema(dataset: str, layer: str) -> str:
    """The schema for one layer: schema("demo", "gold") -> "demo_gold"."""
    if dataset not in PREFIX:
        raise ValueError(f"dataset must be one of {sorted(PREFIX)}, got {dataset!r}")
    if layer not in ("bronze", "silver", "gold"):
        raise ValueError(f"layer must be bronze, silver or gold, got {layer!r}")
    return PREFIX[dataset] + layer


def row_rules(dataset: str) -> bool:
    """The rules rules.py lists by tab and row describe my real sheet only."""
    schema(dataset, "bronze")  # same check on the name
    return dataset == "real"
