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


def publishable(df: pd.DataFrame, key: str, overlapping: bool = False) -> pd.DataFrame:
    """Return the rows of *df* with enough claims and enough members to publish.

    Many claims can still belong to one person, so a group counts as its claims or its
    members, whichever is fewer. Counting it that way inside the suppression, not as a
    filter after it, keeps the hidden groups from being worked out as a difference.

    Groups that *overlap*, such as chronic conditions where one member counts under
    each condition they have, do not add up to a published total, so no difference can
    reveal a hidden one. Only the small groups themselves are dropped.
    """
    sized = df.assign(_size=df[["claims", "members"]].min(axis=1))
    if overlapping:
        return sized[sized["_size"] >= MIN_CLAIMS].drop(columns="_size")
    return suppress_small_groups(sized, [key], count="_size").drop(columns="_size")
