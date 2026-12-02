from collections import defaultdict
from ..primitives import Problem


def apply_changes(previous, incoming):
    keyed = {entry['key']:entry for entry in incoming}
    removed = dict(previous.tombstones)
    visible = dict(previous.rows)
    policy = dict(previous.scoped)
    changed, noops = [], []
    for ref,current in keyed.items():
        source = visible.get(ref)
        revision = current['revision']
        last_removed = removed.get(ref,0)
        last_served = source['revision'] if source else 0
        if revision < max(last_removed,last_served):
            raise Problem('STALE_SOURCE_REVISION',ref,409)
        if revision == max(last_removed,last_served):
            if current != source and not (current['withdraw'] and revision == last_removed):
                raise Problem('EDITION_RECORD_CONFLICT',ref,409)
            noops.append(ref)
            continue
        changed.append(ref)
        if current['withdraw']:
            removed[ref] = revision
            visible.pop(ref,None)
            policy.pop(ref,None)
            continue
        visible[ref] = current
        policy[ref] = current['audience']
    return visible, removed, policy, sorted(changed), sorted(noops)


def recover_rows(active, archive):
    view = {}
    for ref, entry in archive.rows.items():
        if active.tombstones.get(ref,0) < entry['revision']:
            old = set(entry['audience'])
            now = set(active.scoped.get(ref,entry['audience']))
            shared = old & now
            if 'all' in old|now:
                shared = now if 'all' in old else old
            view[ref] = dict(entry,audience=sorted(shared))
    return view, active.tombstones.copy(), active.scoped.copy()


def technique_inventory(packets):
    available = defaultdict(list)
    for packet_id, record in packets.items():
        slip = record['fields']
        if not slip['stock']:
            continue
        for technique in slip['families']:
            available[technique].append((record['opens'], record['closes'], packet_id, slip['stock'], slip['claim_cap']))
    return available


def peak_simultaneous_inventory(options):
    moves = sorted((time, change) for opens, closes, _, quantity, _ in options
                   for time, change in ((opens, quantity), (closes, -quantity)))
    stock, peak = 0, 0
    for _, change in moves:
        stock += change
        peak = max(peak, stock)
    return peak


def summarize_change(before, after):
    catalog = technique_inventory(after)
    previous = technique_inventory(before)
    shelves = []
    for technique, supply in sorted(catalog.items()):
        shelves.append({'technique': technique, 'peak_packs': peak_simultaneous_inventory(supply),
                        'next_restock': min(entry[0] for entry in supply),
                        'max_single_loan': max(entry[4] for entry in supply)})
    return {'stock_by_technique': shelves, 'lost_techniques': sorted(previous.keys()-catalog.keys()),
            'depleted_packets': sorted(name for name in after if not after[name]['fields']['stock'])}
