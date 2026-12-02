from ..primitives import Problem
from collections import Counter

from .contracts import allow, refuse
from ..primitives import integer


def in_stock(record, occupied, at):
    latest = {}
    for receipt in occupied:
        existing = latest.get(receipt['request'])
        if existing is None or existing.get('at', 0) <= receipt.get('at', 0):
            latest[receipt['request']] = receipt
    claims = [receipt.get('units',1) for receipt in latest.values() if receipt['opens'] <= at < receipt['closes']]
    if any(type(amount) is not int or amount <= 0 for amount in claims):
        return 0
    return max(0, record['stock'] - sum(claims))


def evaluate(hits, need, frame, states, intent):
    available, skipped = [], []
    for hit in hits:
        row = hit.row
        pattern = row['fields']
        status = states.get(row['key'])
        count = in_stock(pattern, status.reservations if status else (), frame.at)
        suitable = tuple(sorted(set(pattern['families']) & set(need.families)))
        if need.level != pattern['level'] or (pattern['kit'] and not need.include_kit) or not suitable:
            skipped.append(refuse(hit, 'TECHNIQUE_OR_LEVEL_INELIGIBLE'))
        elif need.bundles > pattern['claim_cap'] or count < max(need.bundles, need.min_left):
            skipped.append(refuse(hit, 'READING_PACKET_STOCK_LOW', available=count))
        else:
            available.append((hit, suitable, count))
    order, covered = [], Counter()
    while available:
        def priority(entry):
            hit, families, units = entry
            diversity = sum(1 / (1 + covered[item]) for item in families)
            return (diversity * 10 + hit.row['fields']['freshness'] + hit.score, units, hit.row['key'])
        selected = max(available, key=priority)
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
    for decision in confirmed:
        part = decision.details.get('remaining')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_remaining'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'packet_claim':review}
