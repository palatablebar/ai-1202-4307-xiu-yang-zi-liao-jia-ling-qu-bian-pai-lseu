from dataclasses import replace

from stitchcards.packet_editions.service import head
from stitchcards.needle_intent.service import prepare
from stitchcards.motif_postings.service import retrieve
from stitchcards.technique_mix.service import decide
from stitchcards.packet_claims.service import snapshot
from stitchcards.primitives import Problem, RequestFrame
from tests import Workspace


class TestDecision(Workspace):
    def choose(self, *, facts=None, altered=None, at=None):
        with self.desk.store.transaction() as tx:
            edition=head(tx)
            live=snapshot(tx,edition,self.at if at is None else at)
        frame=RequestFrame.read({**self.case['normal'],'facts':facts or self.case['normal']['facts'],
                                'at':self.at if at is None else at},self.reader)
        terms=prepare(frame,edition)
        supply=retrieve(terms,edition,frame,live)
        if altered is not None:
            hits=[]
            for hit in supply.hits:
                row=hit.row
                if row['key']=='desk-a':
                    row={**row,'fields':{**row['fields'],**altered}}
                hits.append(replace(hit,row=row))
            supply=replace(supply,hits=tuple(hits))
        return decide(supply,live,frame,terms),supply

    def test_business_rules_select_expected_result(self):
        self.install_catalog()
        self.install_observations()
        choices, evidence=self.choose()
        self.assertGreater(len(evidence.hits),0)
        self.assertEqual(choices.allowed[0].reason,self.case['expect']['baseline'])
        self.assertTrue(choices.allowed[0].details)

    def test_reading_packet_stock_low(self):
        self.install_catalog()
        self.install_observations()
        choices, _ = self.choose(facts={**self.case['normal']['facts'], **{'bundles': 5}})
        self.assertIn('READING_PACKET_STOCK_LOW',{entry.reason for entry in choices.withheld})

    def test_domain_signal_changes_fulfillment_or_visible_results(self):
        self.install_catalog()
        self.install_observations()
        before,_=self.choose()
        for event in self.case['after']:
            self.desk.update(event)
        after,_=self.choose(at=self.at+90)
        evidence = [(r.hit.row['key'],r.reason,r.details) for r in after.allowed]
        previous = [(r.hit.row['key'],r.reason,r.details) for r in before.allowed]
        self.assertNotEqual(evidence,previous)
        considered = {entry.hit.row['key'] for entry in (*after.allowed,*after.withheld)}
        self.assertNotIn('desk-a',considered)
        self.assertEqual({entry.hit.row['key'] for entry in after.allowed},{'desk-b'})

    def test_fully_reserved_listing_names_the_shortage(self):
        self.install_catalog()
        self.install_observations()
        for event in self.case['after']:
            self.desk.update(event)
        result=self.desk.lookup({**self.case['normal'],'request':'shortage-view','at':self.at+90},self.reader)
        self.assertEqual([row['key'] for row in result['rows']],['desk-b'])
        self.assertEqual(result['business_result']['shortages'],['metal-thread'])

    def test_each_candidate_has_exactly_one_disposition(self):
        self.install_catalog()
        self.install_observations()
        choices, supply=self.choose()
        accepted=[entry.hit.row['key'] for entry in (*choices.allowed,*choices.withheld)]
        self.assertCountEqual(accepted,[hit.row['key'] for hit in supply.hits])
        self.assertTrue(all(hit.hit.edition==1 for hit in choices.allowed))

    def test_front_page_offers_each_named_technique(self):
        # TRAP-59: the first screen must leave a choice for every named technique.
        root=self.case['feed']['rows'][0]
        def packet(key,label,families,freshness):
            row=dict(root)
            row.update(key=key,label=label,group='front')
            row['fields']={**root['fields'],'families':families,'freshness':freshness}
            return row
        rows=[packet('popular-one','织金一号',['couching'],8),
              packet('popular-two','织金二号',['couching'],8),
              packet('niche-one','打籽一号',['seed-stitch'],0)]
        self.desk.stage({'batch':'front-feed','rows':rows})
        self.desk.release({'batch':'front-feed','expected':0,'aliases':self.case['aliases'],'at':self.at})
        result=self.desk.lookup({**self.case['normal'],'request':'front-page','query':'绣样','limit':2,
                                 'facts':{'level':1,'bundles':1,'include_kit':False,
                                          'families':['couching','seed-stitch'],'min_left':0}},self.reader)
        self.assertEqual(len(result['rows']),2)
        offered={technique for row in result['rows'] for technique in row['details']['techniques']}
        self.assertEqual(offered,{'couching','seed-stitch'})
        self.assertEqual(result['business_result']['shortages'],[])

    def test_out_of_stock_technique_is_named_and_backfill_follows_setting(self):
        # TRAP-60: a technique with no supply is named; its slot stays empty or is backfilled.
        self.install_catalog()
        self.install_observations()
        facts={**self.case['normal']['facts'],'families':['outline','metal-thread','flat-stitch','gold-wrapped']}
        filled=self.desk.lookup({**self.case['normal'],'request':'backfill-on','facts':facts,'limit':2},self.reader)
        self.assertEqual(filled['business_result']['shortages'],['gold-wrapped'])
        self.assertTrue(filled['business_result']['backfill'])
        self.assertEqual(len(filled['rows']),2)
        spared=self.desk.lookup({**self.case['normal'],'request':'backfill-off',
                                 'facts':{**facts,'backfill':False},'limit':2},self.reader)
        self.assertEqual(spared['business_result']['shortages'],['gold-wrapped'])
        self.assertFalse(spared['business_result']['backfill'])
        self.assertEqual(len(spared['rows']),1)

    def test_backfill_fact_must_be_boolean(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem,'QUERY_BOOLEAN_REQUIRED'):
            self.choose(facts={**self.case['normal']['facts'],'backfill':'yes'})

    def test_rejects_unknown_request_facts(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem,'UNKNOWN_QUERY_FACT'):
            self.choose(facts={**self.case['normal']['facts'],'undefined-runtime-fact':123})

    def test_empty_query_evidence_does_not_admit_out_of_domain_candidate(self):
        self.install_catalog()
        request={**self.case['normal'],'query':'zxqvvpermuted','request':'foreign-input'}
        result=self.desk.lookup(request,self.reader)
        self.assertEqual(result['rows'],[])
        self.assertEqual(result['metrics']['considered'],0)
