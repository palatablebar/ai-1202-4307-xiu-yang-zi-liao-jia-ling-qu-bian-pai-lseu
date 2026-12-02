from ..primitives import Problem
from collections import Counter

from .contracts import allow, refuse
from ..domain import remaining_stock
from ..primitives import integer


def evaluate(hits, need, frame, states, intent):
    available, skipped = [], []
    for hit in hits:
        row = hit.row
        pattern = row['fields']
        status = states.get(row['key'])
        count = remaining_stock(pattern, status.reservations if status else (), frame.at)
        suitable = tuple(sorted(set(pattern['families']) & set(need.families)))
        if need.level != pattern['level'] or (pattern['kit'] and not need.include_kit) or not suitable:
            skipped.append(refuse(hit, 'TECHNIQUE_OR_LEVEL_INELIGIBLE'))
        elif need.bundles > pattern['claim_cap'] or count < max(need.bundles, need.min_left):
            skipped.append(refuse(hit, 'READING_PACKET_STOCK_LOW', available=count))
        else:
            available.append((hit, suitable, count))
    order, covered = [], Counter()
    servable = set().union(*(set(families) for _, families, _ in available))
    unfilled = sum(1 for name in need.families if name not in servable)
    window = frame.size if need.backfill else max(0, frame.size - unfilled)
    front = min(window, len(available))
    while available:
        def priority(entry):
            hit, families, units = entry
            diversity = sum(1 / (1 + covered[item]) for item in families)
            return (diversity * 10 + hit.row['fields']['freshness'] + hit.score, units, hit.row['key'])
        pool = available
        if len(order) < front:
            lacking = [name for name in need.families if not covered[name]]
            boosting = [entry for entry in available if any(name in entry[1] for name in lacking)]
            if boosting:
                pool = boosting
        selected = max(pool, key=priority)
        available.remove(selected)
        hit, families, count = selected
        score = priority(selected)[0]
        order.append(allow(hit, 'TECHNIQUE_IN_STOCK', score, remaining=count, techniques=families,
                           added_techniques=tuple(family for family in families if not covered[family])))
        covered.update(families)
    return order + skipped



def packet_supply(hit, requirements, frame):
    """The published supply remains visible alongside live reservations."""
    listing = hit.row
    row = listing['fields']
    value = row['stock']-requirements.bundles
    return {
        'published_bundle_surplus': round(value, 6),
        'published_stock': row['stock'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if not self.families:
        raise Problem('MISSING_STITCH_TECHNIQUES')



def stock_disposition(requirements, confirmed, excluded):
    review = {
        'packets_per_person': requirements.bundles,
        'requested_techniques': len(requirements.families),
        'minimum_stock': requirements.min_left,
    }
    effects = {reason:0 for reason in ('READING_PACKET_STOCK_LOW', 'TECHNIQUE_OR_LEVEL_INELIGIBLE')}
    measurements = {}
    supplied = set()
    for decision in confirmed:
        part = decision.details.get('remaining')
        if part is not None:
            measurements[decision.hit.row['key']] = part
        supplied.update(decision.details.get('techniques') or ())
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['shortages'] = [name for name in requirements.families if name not in supplied]
    review['backfill'] = requirements.backfill
    review['dispositions'] = effects
    review['observed_remaining'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'packet_claim':review}
