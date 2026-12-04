from __future__ import annotations

import pytest

from icml.recalculation.vintage_root import _verified_informality_extension

HEADER = b"definition,domain,concept,period_end,value\n"
AUGUST = b"new,city,Monteria,2026-08-01,100\nnew,urban,Total,2026-08-01,102\n"
SEPTEMBER = (
    b"new,city,Monteria,2026-09-01,101\nnew,urban,Total,2026-09-01,103\n"
)


def test_exact_baseline_can_be_extended_with_complete_official_keys():
    assert (
        _verified_informality_extension(
            HEADER + AUGUST,
            HEADER + AUGUST + SEPTEMBER,
            "2026-09",
        )
        == 2
    )


@pytest.mark.parametrize(
    ("candidate", "reason"),
    [
        (AUGUST.replace(b",100", b",99") + SEPTEMBER, "revises"),
        (AUGUST + SEPTEMBER.splitlines(keepends=True)[0], "full monthly"),
        (AUGUST + SEPTEMBER + SEPTEMBER, "duplicate"),
    ],
)
def test_revisions_incompleteness_and_duplicates_still_block(
    candidate, reason
):
    with pytest.raises(ValueError, match=reason):
        _verified_informality_extension(
            HEADER + AUGUST,
            HEADER + candidate,
            "2026-09",
        )
