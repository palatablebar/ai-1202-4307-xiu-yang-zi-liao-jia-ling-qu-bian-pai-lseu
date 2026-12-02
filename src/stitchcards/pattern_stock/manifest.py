from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class PatternStockAttributes:
    families: tuple[str, ...]
    stock: int
    claim_cap: int
    freshness: int
    level: int
    kit: bool

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'families', 'stock', 'claim_cap', 'freshness', 'level', 'kit'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'families' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'families')
        families = words(attributes['families'], 'families')
        if 'stock' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'stock')
        stock = integer(attributes['stock'], 'stock', 0, 100000)
        if 'claim_cap' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'claim_cap')
        claim_cap = integer(attributes['claim_cap'], 'claim_cap', 1, 50)
        if 'freshness' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'freshness')
        freshness = integer(attributes['freshness'], 'freshness', 0, 100)
        if 'level' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'level')
        level = integer(attributes['level'], 'level', 0, 12)
        if 'kit' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'kit')
        if type(attributes['kit']) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'kit')
        kit = attributes['kit']
        return cls(
            families=families,
            stock=stock,
            claim_cap=claim_cap,
            freshness=freshness,
            level=level,
            kit=kit,
        )

    def export(self):
        return {
            'families': self.families,
            'stock': self.stock,
            'claim_cap': self.claim_cap,
            'freshness': self.freshness,
            'level': self.level,
            'kit': self.kit,
        }


def packet_allocation(fields):
    if not fields['families'] or fields['stock'] and fields['stock'] < fields['claim_cap']:
        raise Problem('PACKET_LIMIT_EXCEEDS_QUANTITY')


def validate_fields(fields, schema):
    verified = PatternStockAttributes.read(fields).export()
    packet_allocation(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, changes in versions.items():
        revisions = defaultdict(list)
        for file_line, content in changes:
            revisions[content['revision']].append((file_line, content))
        latest_revision = max(revisions)
        for revision in sorted(revisions, reverse=True):
            entries = revisions[revision]
            contents = {fingerprint(body) for _,body in entries}
            if revision < latest_revision:
                discarded = entries
                reason = 'SUPERSEDED_INGEST_VERSION'
            elif len(contents) > 1:
                discarded = entries
                reason = 'HEAD_REQUIRES_RECONCILIATION'
            else:
                ordered.append(entries[0][1])
                discarded = entries[1:]
                reason = 'DUPLICATED_INGEST_VERSION'
            rejected.extend(dict(line=line,error=reason,key=identity) for line,_ in discarded)
    ordered.sort(key=lambda item: item['key'])
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
