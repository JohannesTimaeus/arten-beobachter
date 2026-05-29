"""Unit tests für persistent_cache."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from services.persistent_cache import (
    CacheState, compute_gaps, merge_dedupe, _merge_interval,
)


def _state(coverage):
    return CacheState(
        df=pd.DataFrame({"x": [1]}),
        coverage=coverage,
    )


def empty_state():
    return CacheState(df=pd.DataFrame(), coverage=[])


def assert_eq(actual, expected, label):
    if actual == expected:
        print(f"  ✓ {label}")
    else:
        print(f"  ✗ {label}\n    expected: {expected}\n    actual:   {actual}")


def test_gaps():
    print("compute_gaps:")
    # 1. Cache leer → ganzes Fenster ist Gap
    assert_eq(
        compute_gaps("2025-01-01", "2025-06-30", empty_state()),
        [("2025-01-01", "2025-06-30")],
        "empty cache → full window",
    )

    # 2. User-Range vor Coverage → kompletter User-Range
    assert_eq(
        compute_gaps("2020-01-01", "2020-06-30",
                     _state([("2025-01-01", "2025-10-01")])),
        [("2020-01-01", "2020-06-30")],
        "user range fully before coverage",
    )

    # 3. User-Range nach Coverage → kompletter User-Range
    assert_eq(
        compute_gaps("2026-01-01", "2026-06-30",
                     _state([("2025-01-01", "2025-10-01")])),
        [("2026-01-01", "2026-06-30")],
        "user range fully after coverage",
    )

    # 4. User-Range vollständig innerhalb Coverage, außerhalb Tail → leer
    assert_eq(
        compute_gaps("2024-06-01", "2024-12-31",
                     _state([("2024-01-01", "2025-10-01")])),
        [],
        "fully inside coverage (outside tail)",
    )

    # 5. User-Range überlappt Tail → nur Tail-Bereich
    assert_eq(
        compute_gaps("2025-09-20", "2025-09-30",
                     _state([("2024-01-01", "2025-10-01")])),
        [("2025-09-25", "2025-09-30")],
        "user range overlaps tail",
    )

    # 6. DISJUNKTE Coverage (der Bug-Fall!) — Nov 2025 + Mai 2026 NICHT
    #    als zusammenhängend behandeln.
    assert_eq(
        compute_gaps("2026-01-01", "2026-05-26",
                     _state([("2025-11-01", "2025-11-30"),
                             ("2026-05-12", "2026-05-25")])),
        [("2026-01-01", "2026-05-11"), ("2026-05-19", "2026-05-26")],
        "disjoint coverage: real gap + tail-refresh of latest interval",
    )

    # 7. User-Range deckt alles ab — Front-Gap + Tail-Gap
    assert_eq(
        compute_gaps("2023-01-01", "2025-12-01",
                     _state([("2024-01-01", "2025-10-01")])),
        [("2023-01-01", "2023-12-31"), ("2025-09-25", "2025-12-01")],
        "covers everything — front gap + tail",
    )

    # 8. Tail liegt komplett außerhalb der User-Range → kein Tail-Add
    assert_eq(
        compute_gaps("2024-01-01", "2024-06-30",
                     _state([("2024-01-01", "2024-08-01")])),
        [],
        "user range strictly within coverage, tail outside request",
    )


def test_merge_interval():
    print("\n_merge_interval:")
    # Insert into empty
    assert_eq(
        _merge_interval([], ("2025-01-01", "2025-03-31")),
        [("2025-01-01", "2025-03-31")],
        "insert into empty",
    )
    # Adjacent: [Mar-1, Mar-15] + [Mar-16, Mar-31] → merged
    assert_eq(
        _merge_interval([("2025-03-01", "2025-03-15")], ("2025-03-16", "2025-03-31")),
        [("2025-03-01", "2025-03-31")],
        "adjacent merge",
    )
    # Disjoint: stays separate
    assert_eq(
        _merge_interval([("2025-01-01", "2025-01-31")], ("2025-06-01", "2025-06-30")),
        [("2025-01-01", "2025-01-31"), ("2025-06-01", "2025-06-30")],
        "disjoint stays separate",
    )
    # Overlap: [Mar-1, Mar-31] + [Mar-20, Apr-15] → [Mar-1, Apr-15]
    assert_eq(
        _merge_interval([("2025-03-01", "2025-03-31")], ("2025-03-20", "2025-04-15")),
        [("2025-03-01", "2025-04-15")],
        "overlap merge",
    )
    # New interval bridges two existing
    assert_eq(
        _merge_interval(
            [("2025-01-01", "2025-01-31"), ("2025-06-01", "2025-06-30")],
            ("2025-01-15", "2025-06-15"),
        ),
        [("2025-01-01", "2025-06-30")],
        "bridging merge",
    )


def test_merge_dedupe():
    print("\nmerge_dedupe:")
    e = pd.DataFrame({"url": ["a", "b"], "v": [1, 2]})
    n = pd.DataFrame({"url": ["b", "c"], "v": [99, 3]})
    out = merge_dedupe(e, n)
    assert_eq(set(out["url"].tolist()), {"a", "b", "c"}, "union of urls")
    b_row = out[out["url"] == "b"]
    assert_eq(int(b_row["v"].iloc[0]), 99, "duplicate: new value wins")
    assert_eq(len(merge_dedupe(pd.DataFrame(), n)), 2, "empty existing")
    assert_eq(len(merge_dedupe(e, pd.DataFrame())), 2, "empty new")


if __name__ == "__main__":
    test_gaps()
    test_merge_interval()
    test_merge_dedupe()
