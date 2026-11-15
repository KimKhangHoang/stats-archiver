"""The rows the archiver stores, one class per table."""

from dataclasses import dataclass
from datetime import date
from typing import Literal

TrafficKind = Literal["views", "clones"]


@dataclass(frozen=True)
class TrafficDay:
    """Views or clones for one repo on one UTC day."""

    repo: str
    day: date
    kind: TrafficKind
    count: int
    uniques: int


@dataclass(frozen=True)
class ReferrerSnapshot:
    """A referrer's 14-day total for one repo, as it stood on the day it was captured."""

    repo: str
    captured_on: date
    referrer: str
    count: int
    uniques: int


@dataclass(frozen=True)
class PathSnapshot:
    """A popular path's 14-day total for one repo, as it stood on the day it was captured."""

    repo: str
    captured_on: date
    path: str
    title: str
    count: int
    uniques: int


@dataclass(frozen=True)
class GoatCounterDay:
    """Visitors to one page or event on one day, in the GoatCounter account's time zone."""

    site: str
    path: str
    is_event: bool
    day: date
    count: int
