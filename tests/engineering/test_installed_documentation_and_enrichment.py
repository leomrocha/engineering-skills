"""Review published documentation examples and discovery records offline."""
import unittest
from .test_installed_fhwa_civil_review import DB, ROOT, call, needs_old_schema


class DocumentationAndEnrichment(unittest.TestCase):
    def resource(self, snapshot, rid, role='independent-technical-reviewer'):
        route = call('scripts/package.py', 'route', role, '--mode', 'local-retrieval')
        self.assertEqual(route['procedure']['id'], 'knowledge-search')
        pin = dict(id=rid, rev=1, snapshot=snapshot)
        record = call('kb/resources.py', '--db', DB, 'get', data=pin)
        citation = call('kb/resources.py', '--db', DB, 'source', data=pin)['citation']

        def check(facts, expected, scope=None):
            result = call('kb/resources.py', '--db', DB, 'evaluate',
                          data=dict(pin, scope=record['scope'] if scope is None else scope, facts=facts))
            self.assertEqual(result['outcome'], expected)
            return result

        return record, citation, check

    @needs_old_schema
    def test_library_catalogue_example(self):
        _, source, check = self.resource('rfc-problem-description', 'R-RFC9457-DOC-HUMAN-TEXT')
        self.assertEqual(source['issuer'], 'IETF')
        self.assertIn('§§3.1.3–3.1.4', source['locator'])
        self.assertIn('optional field', source['limits'])
        title = {'title_role': 'problem type summary'}
        complete = dict(title, detail_role='specific occurrence')
        check(complete, 'PASS')
        check(dict(title, detail_role='problem type summary'), 'FAIL')
        check(title, 'UNKNOWN')
        check(complete, 'NOT_APPLICABLE', 'require both fields in each transmitted message')

    @needs_old_schema
    def test_catalogue_event_glossary(self):
        _, source, check = self.resource('rfc-message-meaning', 'R-RFC5424-DOC-MESSAGE-MEANING')
        self.assertEqual(source['issuer'], 'IETF')
        self.assertIn('§6.2.7 MSGID', source['locator'])
        vocabulary = {'id_vocabulary': 'application defined'}
        complete = dict(vocabulary, event_meanings='same event type')
        check(complete, 'PASS')
        check(dict(vocabulary, event_meanings='different meanings'), 'FAIL')
        check(vocabulary, 'UNKNOWN')
        check(complete, 'NOT_APPLICABLE', 'delivery of an event to a log service')

    @needs_old_schema
    def test_temporary_mailbox_documentation(self):
        _, source, check = self.resource('rfc-mail-status-note', 'R-RFC3463-DOC-DISABLED-MAILBOX')
        self.assertEqual(source['issuer'], 'IETF')
        self.assertIn('X.2.1, printed p. 7', source['locator'])
        complete = dict(mailbox_exists='yes', failure_class='transient')
        check(complete, 'PASS')
        check(dict(complete, failure_class='permanent'), 'FAIL')
        check({'mailbox_exists': 'yes'}, 'UNKNOWN')
        check(complete, 'NOT_APPLICABLE', 'disabled mailbox with unspecified duration')

    @needs_old_schema
    def test_wiki_discovery_to_pinned_primary(self):
        record, source, check = self.resource('wiki-interface-reference','R-WIKI-INTERFACE-TOPIC')
        self.assertEqual(record['kind'], 'reference')
        self.assertEqual(source['revision'], 'oldid 1389050366')
        self.assertIn('Interface_design', source['locator'])
        facts = dict(interface_end_a='catalogue', interface_end_b='reader', responsibility_assignment='library',
                     defining_document_version='SYN-1')
        check(facts, 'UNKNOWN')
        link = next(link for link in record['links'] if link['relation'] == 'related_to')
        self.assertEqual(link['target'], 'R-INT-ENDS')
        primary, citation, assess = self.resource('wiki-interface-reference', link['target'])
        self.assertEqual(citation['issuer'], 'ECSS')
        self.assertIn('ECSS-E-ST-10-24_1290007', citation['locator'])
        assess(facts, 'PASS')
        assess(facts, 'NOT_APPLICABLE', record['scope'])

    @needs_old_schema
    def test_existing_dbpedia_link(self):
        links = call('kb/catalog.py', '--db', DB, 'links', 'DBP-SE')
        related = next(row for row in links if row['predicate'] == 'related_primary' and row['object_id'] == 'NASA-VR')
        self.assertEqual(related['scope'], 'concept identifier')
        self.assertIn('Product verification reports', related['locator'])
        self.assertEqual(related['url'], 'https://www.nasa.gov/reference/5-3-product-verification/')

    @needs_old_schema
    def test_phase_one_standalone_finding(self):
        _, source, check = self.resource('mco-board-finding', 'R-MCO-BOARD-STANDALONE-FINDING')
        self.assertEqual(source['issuer'], 'NASA')
        self.assertIn('Phase I, §8 Phase II Plan', source['locator'])
        self.assertIn('historical investigation plan', source['limits'])
        disposition = {'finding_disposition': 'standalone'}
        complete = dict(disposition, missing_recommendation='permitted by this plan')
        check(complete, 'PASS')
        check(dict(disposition, missing_recommendation='always prohibited'), 'FAIL')
        check(disposition, 'UNKNOWN')
        check(complete, 'NOT_APPLICABLE', 'new project review board')

    @needs_old_schema
    def test_phase_two_action_record(self):
        _, source, check = self.resource('mco-checklist-action', 'R-MCO2-BOARD-NEGATIVE-RESPONSE')
        self.assertEqual(source['issuer'], 'NASA')
        self.assertIn('Phase II, §6', source['locator'])
        self.assertIn('printed p. 43', source['locator'])
        trace = {'action_trace': 'tracked from report through closure'}
        complete = dict(trace, resolution_timetable='recorded')
        check(complete, 'PASS')
        check(dict(trace, resolution_timetable='absent from reviewed register'), 'FAIL')
        check(trace, 'UNKNOWN')
        check(complete, 'NOT_APPLICABLE', 'present project readiness verdict')
