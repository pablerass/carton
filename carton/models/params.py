from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated

from pydantic import AfterValidator, Field, PositiveInt

from .intervals import Interval, Intervals

PlayersInterval = Interval[PositiveInt]
PlayTime = Interval[PositiveInt]
MinAge = PositiveInt


def _not_year_zero(year: int) -> int:
    if year == 0:
        raise ValueError("There is no year 0, years before Christ are negative")
    return year


# Negative years are before Christ, as in BGG
Year = Annotated[int, Field(le=9999), AfterValidator(_not_year_zero)]
Rating = Annotated[float, Field(ge=1, le=10)]
Weight = Annotated[float, Field(ge=1, le=5)]  # BGG complexity, from 1 (light) to 5 (heavy)
Rank = PositiveInt


class Players(Intervals[PositiveInt]):
    @classmethod
    def from_values(cls, values: Iterable[int]) -> Players:
        """Build Players grouping consecutive numbers of players in the same interval."""
        groups: list[list[int]] = []
        for value in sorted(set(values)):
            if groups and value == groups[-1][-1] + 1:
                groups[-1].append(value)
            else:
                groups.append([value])

        return cls.from_list(groups)
