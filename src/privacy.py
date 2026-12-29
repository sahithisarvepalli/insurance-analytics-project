"""Hide small groups before a summary is published (see docs/small-cell-suppression.md)."""

from __future__ import annotations

import pandas as pd

# CMS cell size suppression policy: never publish a count of 1 to 10.
MIN_CLAIMS = 11


def suppress_small_groups(df: pd.DataFrame, by: list[str], count: str = "claims") -> pd.DataFrame:
    """Return the rows of *df* whose groups are large enough to publish.

    Groups with fewer than ``MIN_CLAIMS`` claims are dropped. If the dropped
    groups add up to fewer than ``MIN_CLAIMS``, the next smallest is dropped too,
    so the hidden amount can't be worked out as the total minus the visible groups.

    *by* lists the grouping columns, outermost first. Each level is checked within
    the one before, so ``["member_region", "in_network"]`` checks regions, then
    the network split inside each region.

    *count* names the column that is counted, ``claims`` by default.
    """
    for depth in range(1, len(by) + 1):
        keys = by[:depth]
        groups = df.groupby(keys, dropna=False)[count].sum().reset_index().sort_values(count)
        claims = groups[count]
        if depth == 1:
            running = claims.cumsum()
        else:
            running = groups.groupby(keys[:-1], dropna=False)[count].cumsum()
        smaller = running - claims  # claims in all smaller groups
        keep = (claims >= MIN_CLAIMS) & ((smaller == 0) | (smaller >= MIN_CLAIMS))
        df = df.merge(groups.loc[keep, keys], on=keys)
    return df
