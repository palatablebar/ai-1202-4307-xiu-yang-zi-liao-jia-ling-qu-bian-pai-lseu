from functools import lru_cache
from .contracts import Hit, Retrieval, visible_listing
from .postings import Postings, domain_lane, rank_fuse, top_up_coverage
from ..primitives import Problem, decode, stable


@lru_cache(maxsize=12)
def scoped_index(serialized, stamp):
    return Postings(decode(serialized))


def ordered_candidates(scores):
    """Candidates with text evidence always outrank rarity-only ones."""
    return sorted(scores,key=lambda ref: (not ({'lexical','character'} & set(scores[ref][1])),
                                          -scores[ref][0],ref))


def retrieve(intent, edition, frame, live):
    labels = (edition.number, edition.stamp)
    if labels != (intent.edition,intent.stamp) or live.edition != labels[0]:
        raise Problem('RETRIEVAL_VERSION_CHANGED',status=409)
    pool = tuple(row for reference,row in sorted(edition.rows.items())
                 if visible_listing(row,frame.actor,frame.at,live.states.get(reference)))
    route_labels = ('lexical','character','domain')
    if not pool or not intent.positive:
        return Retrieval(*labels,(),len(pool),dict.fromkeys(route_labels,0))
    indexed = scoped_index(stable(pool),intent.stamp)
    terms = intent.positive
    visible = indexed.eligible(intent.excluded)
    broad = indexed.lexical(terms,visible)
    exact = indexed.secondary(terms,visible)
    palette = domain_lane(indexed,intent,set(broad).union(exact))
    counts = {name:len(values) for name,values in zip(route_labels,(broad,exact,palette),strict=True)}
    budget = max(16,frame.size*4)
    scores = rank_fuse(dict(zip(route_labels,(broad,exact,palette),strict=True)),budget)
    scores = top_up_coverage(scores,indexed,intent,visible,budget)
    ledger = []
    for ref in ordered_candidates(scores):
        rating,evidence = scores[ref]
        entity = indexed.documents[ref]
        ledger.append(Hit(entity,rating,evidence,indexed.matched(ref,terms),labels[0]))
    return Retrieval(*labels,tuple(ledger),len(pool),counts)
