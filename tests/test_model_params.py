import pytest
from pydantic import PositiveInt, TypeAdapter, ValidationError

from carton.models.intervals import Interval, Intervals
from carton.models.params import MinAge, Players, PlayersInterval, PlayTime, Year


def test_intervals():
    with pytest.raises(ValidationError):
        Interval[PositiveInt](lower=0, upper=4)

    with pytest.raises(ValidationError):
        Interval[int](lower=5, upper=1)

    assert str(Interval[PositiveInt](lower=1, upper=4)) == '1-4'
    assert str(Interval[PositiveInt].from_list([1, 3, 4, 6])) == '1-6'


def test_players():
    players_interval = PlayersInterval(lower=1, upper=4)
    assert str(players_interval) == '1-4'
    assert isinstance(Players(intervals=[players_interval]), Intervals)
    assert str(Players(intervals=[players_interval])) == '1-4'

    assert str(Players.from_list([[1, 4, 3]])) == '1-4'
    assert str(Players.from_list([[1, 2], [4]])) == '1-2, 4'


def test_players_from_values():
    assert isinstance(Players.from_values([1, 2, 3]), Players)
    assert str(Players.from_values([1, 2, 3])) == '1-3'
    assert str(Players.from_values([5, 2, 1, 3])) == '1-3, 5'
    assert str(Players.from_values([2, 4, 6])) == '2, 4, 6'
    assert Players.from_values([]) == Players(intervals=[])

    with pytest.raises(ValidationError):
        Players.from_values([0, 1])


def test_play_time():
    assert str(PlayTime(lower=30, upper=240)) == '30-240'


def test_min_age():
    assert TypeAdapter(MinAge).validate_python('1') == 1

    with pytest.raises(ValidationError):
        TypeAdapter(MinAge).validate_python(0)


@pytest.mark.parametrize('year', [2024, 1, -100])
def test_year(year):
    assert TypeAdapter(Year).validate_python(year) == year


@pytest.mark.parametrize('year', [0, 10000])
def test_invalid_year(year):
    with pytest.raises(ValidationError):
        TypeAdapter(Year).validate_python(year)
