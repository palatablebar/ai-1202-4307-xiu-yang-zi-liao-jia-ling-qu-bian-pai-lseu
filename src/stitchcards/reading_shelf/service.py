from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    trace = connection.execute('''SELECT edition,signal_head,question,input_stamp,response FROM served_requests
        WHERE owner=:owner AND request_id=:request''',{'owner':owner,'request':request}).fetchone()
    if trace:
        out = dict(trace)
        out['result'] = decode(out.pop('response'))
        return out
    return None


def guard(connection, owner, request, message):
    current = fingerprint(message)
    note = stored(connection,owner,request)
    if not note or note['input_stamp'] == current:
        return note,current
    raise Problem('REQUEST_ID_CONFLICT','request',409)


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    response = render(frame,terms,retrieval,policy).summary()
    response_text = stable(response)
    if original is None:
        connection.execute('''INSERT INTO served_requests(owner,request_id,input_stamp,edition,signal_head,question,response)
            VALUES (?,?,?,?,?,?,?)''',(owner,frame.request,stamp,policy.edition,policy.signal_head,terms.original,response_text))
    elif response_text != stable(original['result']):
        connection.execute('UPDATE served_requests SET edition=?,signal_head=?,question=?,response=? WHERE owner=? AND request_id=?',
                           (terms.edition,policy.signal_head,terms.original,response_text,owner,frame.request))
    return response


def previous(connection, actor, follows):
    if follows:
        entry = connection.execute('SELECT question,edition FROM served_requests WHERE request_id=? AND owner=?',(follows,actor)).fetchone()
        if entry:
            return dict(entry)
    return None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'packet_shelf':inspect_pattern_offers(receipts)}


def inspect_pattern_offers(receipts):
    from collections import Counter

    first_seen, offered, shortages = Counter(), Counter(), 0
    for shelf in receipts:
        shortages += shelf['filters'].get('READING_PACKET_STOCK_LOW',0)
        for position, packet in enumerate(shelf['rows']):
            arrangement = packet['details']
            offered.update(arrangement['techniques'])
            if position == 0:
                first_seen.update(arrangement['added_techniques'])
    skew = {style: round(first_seen[style] / count, 4) for style,count in offered.items()}
    return {'placements_per_technique': dict(offered), 'first_position_share': skew,
            'stock_shortage_refusals': shortages,'packet_placements':packet_surface(receipts)}


def packet_surface(receipts):
    series = {}
    for display in receipts:
        position = 0
        for row in display['rows']:
            position += 1
            packet = row['details']
            counts = series.setdefault(row['key'], {'lowest_remaining':packet['remaining'],'best_rank':position,'front_page_appearances':0})
            counts['best_rank'] = min(position,counts['best_rank'])
            counts['lowest_remaining'] = min(counts['lowest_remaining'],packet['remaining'])
            counts['front_page_appearances'] += position == 1
    return series
