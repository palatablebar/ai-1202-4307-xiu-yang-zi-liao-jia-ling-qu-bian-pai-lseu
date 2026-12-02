from dataclasses import replace

from stitchcards.packet_editions.service import head
from stitchcards.needle_intent.service import prepare
from stitchcards.motif_postings.contracts import visible_listing
from stitchcards.motif_postings.postings import rank_fuse
from stitchcards.motif_postings.service import ordered_candidates, retrieve
from stitchcards.packet_claims.contracts import LiveView, Signal
from stitchcards.primitives import Problem, RequestFrame
from tests import Workspace


class TestRecall(Workspace):
    def search(self, *, state=None, at=None, query=None, facts=None):
        with self.desk.store.transaction() as tx:
            current = head(tx)
        request = {**self.case['normal'],'at':self.at if at is None else at}
        if query is not None:
            request['query'] = query
        if facts is not None:
            request['facts'] = facts
        frame = RequestFrame.read(request,self.reader)
        terms = prepare(frame,current)
        health = LiveView(current.number,1,state or {})
        return retrieve(terms,current,frame,health)

    def test_rank_fusion_is_invariant_under_channel_scaling(self):
        # TRAP-50: unrelated scales must not swamp the other retrieval path.
        raw = {'lex':{'first':2,'second':1},'metadata':{'second':500,'first':2}}
        expected = rank_fuse(raw,20)
        scaled = {**raw,'metadata':{'second':500_000_000,'first':2_000_000}}
        self.assertEqual(rank_fuse(scaled,20),expected)
        self.assertAlmostEqual(expected['first'][0],1/29+1/30)
        self.assertEqual(expected['first'][1],('lex','metadata'))

    def test_all_masked_returns_empty(self):
        # TRAP-35: an empty authorized set cannot cause an invalid score or ranking.
        self.install_catalog()
        live={row['key']:Signal(blocked=True) for row in self.case['feed']['rows']}
        results = self.search(state=live)
        self.assertEqual(results.hits,())
        self.assertEqual(results.pool_size,0)
        self.assertEqual(sum(results.route_counts.values()),0)

    def test_fully_reserved_listing_fails_inverted_recall(self):
        # TRAP-56: an occupied-empty listing drops out of the inverted recall.
        self.install_catalog()
        claim={'request':'front-desk','opens':self.at,'closes':self.at+500,'units':12,'at':self.at}
        state={'desk-a':Signal(reservations=[dict(claim)])}
        hits={hit.row['key'] for hit in self.search(state=state,at=self.at+30).hits}
        self.assertNotIn('desk-a',hits)
        self.assertIn('desk-b',hits)
        partial={'desk-a':Signal(reservations=[dict(claim,units=3)])}
        self.assertIn('desk-a',{hit.row['key'] for hit in self.search(state=partial,at=self.at+30).hits})

    def test_empty_stock_listing_fails_inverted_recall(self):
        # TRAP-56: a published-empty listing is likewise invalid at recall time.
        row=self.case['feed']['rows'][0]
        self.assertTrue(visible_listing(row,self.reader,self.at,None))
        drained={**row,'fields':{**row['fields'],'stock':0}}
        self.assertFalse(visible_listing(drained,self.reader,self.at,None))

    def test_named_technique_keeps_a_candidate_beyond_lane_budget(self):
        # TRAP-57: a niche named technique survives popular lanes filling the budget.
        niche=dict(self.case['feed']['rows'][0])
        niche.update(key='niche-proof',label='打籽留存册',body='冷门针法专藏。',tags=['打籽'])
        niche['fields']={**niche['fields'],'families':['seed-stitch'],'freshness':1}
        rows=[self.case['feed']['rows'][0],self.case['feed']['rows'][1],niche]
        self.desk.stage({'batch':'niche-feed','rows':rows})
        self.desk.release({'batch':'niche-feed','expected':0,'aliases':self.case['aliases'],'at':self.at})
        facts={**self.case['normal']['facts'],'families':['outline','metal-thread','flat-stitch','seed-stitch']}
        result=self.search(facts=facts)
        keys=[hit.row['key'] for hit in result.hits]
        self.assertIn('niche-proof',keys)
        self.assertLess(keys.index('desk-a'),keys.index('niche-proof'))
        self.assertLess(keys.index('desk-b'),keys.index('niche-proof'))
        rarity=next(hit for hit in result.hits if hit.row['key']=='niche-proof')
        self.assertEqual(rarity.routes,('domain',))

    def test_rarity_only_candidate_never_outranks_text_match(self):
        # TRAP-58: rarity-only evidence cannot outrank a clear textual match.
        scores={'rarity-only':(1/29,('domain',)),'on-topic':(1/48,('lexical',))}
        self.assertEqual(ordered_candidates(scores),['on-topic','rarity-only'])
        mixed={'both':(1/40,('character','domain')),'rare':(1/29,('domain',))}
        self.assertEqual(ordered_candidates(mixed),['both','rare'])

    def test_protected_documents_absent_from_retrieval(self):
        self.install_catalog()
        candidates=self.search().hits
        self.assertIn('desk-a',{hit.row['key'] for hit in candidates})
        self.assertTrue(all(hit.row['key']!='restricted-proof' for hit in candidates))
        self.assertTrue(all(hit.edition==1 for hit in candidates))

    def test_expiry_is_half_open(self):
        # TRAP-23: the end boundary belongs to the following interval.
        self.install_catalog()
        row=self.case['feed']['rows'][0]
        self.assertIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']-1).hits})
        self.assertNotIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']).hits})

    def test_exclusion_applies_to_every_channel(self):
        self.install_catalog()
        term=self.case['feed']['rows'][0]['tags'][0]
        result=self.search(query=self.case['normal']['query']+' -'+term)
        self.assertEqual(result.hits,())

    def test_retrieval_is_version_bound(self):
        self.install_catalog()
        with self.desk.store.transaction() as tx:
            catalog=head(tx)
        frame=RequestFrame.read(self.case['normal'],self.reader)
        terms=replace(prepare(frame,catalog),stamp='outdated')
        with self.assertRaisesRegex(Problem,'RETRIEVAL_VERSION_CHANGED'):
            retrieve(terms,catalog,frame,LiveView(catalog.number,0,{}))
