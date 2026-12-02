from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class NeedleIntent:
    level: int
    bundles: int
    include_kit: bool
    families: tuple[str, ...]
    min_left: int
    backfill: bool = True

    @classmethod
    def read(cls, values):
        supported = {'backfill', 'bundles', 'families', 'include_kit', 'level', 'locale', 'min_left'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        include_kit = values.get('include_kit')
        if type(include_kit) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'include_kit')
        backfill = values.get('backfill', True)
        if type(backfill) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'backfill')
        parsed = cls(
            level=integer(values.get('level'), 'level'),
            bundles=integer(values.get('bundles'), 'bundles', 1, 20),
            include_kit=include_kit,
            families=words(values.get('families'), 'families'),
            min_left=integer(values.get('min_left'), 'min_left', 0, 500),
            backfill=backfill,
        )
        return parsed
