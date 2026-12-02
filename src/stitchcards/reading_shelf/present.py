from collections import defaultdict


def public_entry(chosen, rank):
    card = chosen.hit
    view = {key:card.row[key] for key in ('key','group','revision','label')}
    view.update(details=dict(chosen.details.items()),reason=chosen.reason,until=card.row['closes'])
    view['rank'] = rank
    view['sources'] = [how for how in card.routes]
    view['matched'] = [span for span in card.overlap]
    view['score'] = round(chosen.value,6)
    return view


def compile_result(frame, query, retrieved, decided):
    classifications = defaultdict(int)
    claim = decided.review.get('packet_claim', {})
    shortages = tuple(claim.get('shortages', ()))
    capacity = frame.size if claim.get('backfill', True) else max(0, frame.size - len(shortages))
    whitelist = []
    for candidate in decided.allowed:
        if len(whitelist) >= capacity:
            break
        whitelist.append(public_entry(candidate,1+len(whitelist)))
    for rejected in decided.withheld:
        classifications[rejected.reason] += 1
    eligibility = len(decided.allowed)
    excluded = sum(classifications.values())
    if eligibility+excluded != len(retrieved.hits):
        raise RuntimeError('candidate list and response verdicts disagree')
    probable = sum(any(term in entry['matched'] for entry in whitelist) for term in query.positive)
    report = {'query_coverage':probable/max(1,len(query.positive)),'withheld':excluded,'eligible':eligibility,
              'rendered':len(whitelist),'considered':excluded+eligibility,'indexed':retrieved.pool_size}
    return whitelist,classifications,report


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    claim = policy.review.get('packet_claim', {})
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'list-patterns',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms,claim), 'packet_shelf': packet_shelf(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query, claim):
    first_position = {}
    signatures = set()
    for offset, card in enumerate(rows,1):
        first_position.setdefault(card['group'],offset)
        signatures.add(tuple(card['sources']))
    position = sorted(first_position.items(),key=lambda pair:pair[1])
    return {'groups_reached':len(first_position),'first_positions':dict(position),
            'distinct_retrieval_paths':len(signatures),'front_page_size':len(rows),
            'shortages':list(claim.get('shortages', ())),'backfill':bool(claim.get('backfill', True))}


def packet_shelf(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    largest_available_stack = max((line['details']['remaining'] for line in issued if line['details'].get('remaining') is not None),default=None)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    return {'largest_available_stack':largest_available_stack,'issued_by_group':scoped,'omitted_candidates':stat['eligible']-stat['rendered']}
