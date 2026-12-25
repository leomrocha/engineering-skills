import json
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kb'))
from annotation_schema import public_annotations, validate_annotation_fields


WITHHELD = {'annotations_withheld': {
    'quantities': '1 of 1 entries of quantities have no valid form, so this reply does not hold them: quantities[0].'}}


class PublicAnnotationSchema(unittest.TestCase):
    def test_an_invalid_entry_takes_no_other_entry_out(self):
        bore, length = dict(name='bore', value=20, unit='mm'), dict(name='length', value=5, status='estimated', private='secret')
        value = dict(quantities=[bore, length], coordinates=[dict(axis='x', value=1), dict(axis='y')])
        found = public_annotations(value)
        self.assertEqual(found, dict(schema_version=1, quantities=[bore], coordinates=[dict(axis='x', value=1)], annotations_withheld=dict(
            quantities='1 of 2 entries of quantities have no valid form, so this reply does not hold them: quantities[1].',
            coordinates='1 of 2 entries of coordinates have no valid form, so this reply does not hold them: coordinates[1].')))
        self.assertEqual(validate_annotation_fields(value), ['coordinates[1]', 'quantities[1]'])
        self.assertEqual(public_annotations(dict(quantities=[length])), WITHHELD)
        self.assertNotIn('annotations_withheld', public_annotations(dict(quantities=[bore])))

    def test_common_schema_projects_named_quantities_and_evidence_groups(self):
        value = {
            'schema_version': 1,
            'quantities': [
                {'name': 'mortise_width', 'value': 30, 'unit': 'mm', 'status': 'source_reported',
                 'evidence_role': 'drawing_dimension', 'source__locator': {'page': 96, 'figure': 22}},
                {'name': 'member_width', 'value': '60', 'unit': 'mm', 'status': 'source_reported'},
            ],
            'ratio': {'numerator': 1, 'denominator': 2},
            'source': [{'source_id': 'SRC-1', 'edition': '2014', 'page': 96, 'figure': 22,
                        'passage': 'p:96:0033', 'evidence_role': 'source_reported'}],
            'figure': {'number': 22, 'type': 'dimensioned_drawing', 'caption': 'Post and purlin',
                       'axes': ['x', 'y'], 'scale': '1:2', 'legend': 'Mortise'},
            'media': [{'reference_id': 'media-1', 'region': 'upper-left', 'timestamp': '00:01:02',
                       'description': 'Joint detail', 'kind': 'image'}],
            'operating_conditions': [{'name': 'load', 'value': 1200, 'unit': 'N', 'status': 'verified'}],
            'verification_status': 'verified',
            'applicability': {'constraints': ['interior frame'], 'exceptions': ['temporary bracing'],
                              'valid_from': '2014-01-01'},
            'unresolved': ['source does not state timber species'],
            'private_key': 'secret',
        }
        self.assertEqual(public_annotations(json.dumps(value)), {k: v for k, v in value.items() if k != 'private_key'})

    def test_invalid_common_fields_drop_without_changing_fact_data(self):
        raw = {'object': '30 60', 'passage_id': 'p:96:0033', 'annotations': json.dumps({
            'quantities': [{'name': 'width', 'value': float('nan'), 'unit': 'mm'}],
            'ratio': [1, 0], 'confidence': float('nan'), 'unresolved': ['unknown unit', {'secret': 'x'}],
            'author_id': 'private',
        })}
        projected = public_annotations(raw['annotations'])
        self.assertEqual(projected, WITHHELD)
        self.assertEqual((raw['object'], raw['passage_id']), ('30 60', 'p:96:0033'))
        self.assertEqual(validate_annotation_fields(raw['annotations']),
                         ['confidence', 'quantities[0]', 'ratio', 'unresolved'])
        siblings = public_annotations({'schema_version': 1,
            'quantities': [{'name': 'width', 'value': 30, 'unit': 'mm', 'status': 'source_reported'}],
            'dimensions': [{'name': [], 'value': 30}], 'verification_status': ['verified']})
        self.assertIn('quantities', siblings)
        self.assertNotIn('dimensions', siblings)
        self.assertNotIn('verification_status', siblings)
        self.assertIsNone(public_annotations({'schema_version': 2,
                                              'quantities': [{'name': 'width', 'value': 30}]}))
        self.assertNotIn('quantities', public_annotations({'quantities': [{'name': 'width', 'value': 10**400, 'unit': 'mm'}]}))

    def test_alias_extensions_require_exact_type_and_explicit_visibility(self):
        annotations = {'project_code': 'A-7', 'review_count': 3, 'author_id': 'private'}
        extension = {'project_code': {'type': 'string', 'visible': True},
                     'review_count': {'type': 'number', 'visible': False}}
        self.assertEqual(public_annotations(annotations, extension), {'project_code': 'A-7'})
        self.assertIsNone(public_annotations(annotations))
        self.assertIsNone(public_annotations({'project_code': 7}, extension))

    def test_ratio_accepts_pair_and_dimension_status_object(self):
        self.assertEqual(public_annotations({'ratio': [1, 2]}), {'ratio': [1, 2], 'schema_version': 1})
        ratio = {'numerator': 1, 'denominator': 2, 'dimension': 'width ratio', 'status': 'source_reported'}
        self.assertEqual(public_annotations({'ratio': ratio}), {'ratio': ratio, 'schema_version': 1})
        self.assertIsNone(public_annotations({'ratio': {**ratio, 'private': 'x'}}))

    def test_explicit_unsupported_version_keeps_only_original_legacy_fields(self):
        annotations = {'schema_version': 9, 'source_id': 'SRC-1', 'numbers': [30], 'ratio': [1, 2],
                       'unit': 'mm', 'evidence_role': 'drawing_dimension', 'unresolved': ['open']}
        self.assertEqual(public_annotations(annotations), {'source_id': 'SRC-1'})

    def test_legacy_mapping_and_no_unit_annotations_keep_their_shapes(self):
        annotations = {'mapping_justification': 'manual review', 'mapping_date': '2026-12-16',
                       'mapping_private_notes': 'must remain private',
                       'confidence': 0.9, 'source_id': 'SRC-01', 'unit_status': 'unknown',
                       'printed_values': ['.30', '.70'], 'punctuation_review': [
                           {'location': 'plan', 'readable_digits': '30', 'unresolved': 'point obscured',
                            'reviewer_email': 'private@example.test'}]}
        result = public_annotations(annotations)
        self.assertEqual(result['mapping_justification'], 'manual review')
        self.assertNotIn('mapping_private_notes', result)
        self.assertEqual(result['printed_values'], ['.30', '.70'])
        self.assertNotIn('reviewer_email', result['punctuation_review'][0])
        self.assertEqual(result['confidence'], 0.9)

    def test_closed_nested_objects_reject_arbitrary_children(self):
        for value in (
            {'reference_frame': {'name': {'secret': 'x'}}},
            {'orientation': {'value': 1, 'reference_frame': {'name': 'local'}}},
            {'quantities': [{'name': 'width', 'value': 30, 'tolerance': {'value': 1, 'unit': 'mm', 'secret': 'x'}}]},
            {'figure': {'number': 22, 'axes': [{'axis': 'x', 'label': 'D', 'private': 'x'}]}},
        ):
            projected = public_annotations({'schema_version': 1, **value})
            self.assertEqual(projected, {
                'schema_version': 1, **(WITHHELD if 'quantities' in value else {})})

    def test_page_locator_keeps_nested_document_geometry(self):
        locator = {'document_id': 'doc:fixture-1',
                   'physical_page': 96, 'printed_page': 144, 'secondary_printed_page': None,
                   'bbox': {'l': 190.302, 't': 116.19406, 'r': 404.97265, 'b': 144.83278,
                            'coord_origin': 'TOPLEFT'},
                   'coordinate_origin': 'TOPLEFT', 'passage_locator': 'Page 96 beam section'}
        source = {'source_id': 'SRC-1', 'source_language': 'en',
                  'span_language': 'en', 'printed_values': ['35 × 45 mm'],
                  'unit_status': 'source context supplies mm',
                  'view': 'PDF page 96 beam section.',
                  'source__locator': locator, 'producer_note': 'private'}
        result = public_annotations(source)
        self.assertEqual(result['source__locator'], locator)
        self.assertEqual(result['printed_values'], source['printed_values'])
        self.assertNotIn('source_language', result)
        self.assertNotIn('producer_note', result)
        invalid = dict(source, source__locator={**locator, 'bbox': {**locator['bbox'], 'private': 'x'}})
        self.assertNotIn('source__locator', public_annotations(invalid))

    def test_figure_roles_axes_and_scope_project_as_separate_fields(self):
        value = {'schema_version': 1, 'figure': 22, 'figure_role': 'axis_label',
                 'source_scope': 'printed figure axis label', 'axis': 'horizontal',
                 'axis_scope': 'horizontal label for a plotted quantity',
                 'dimension_value_status': 'unresolved for an individual specimen',
                 'reference_line_role': 'aggregate chart comparison',
                 'specimen_relation': 'unresolved', 'mating_face_datums': 'unresolved',
                 'opposing_geometry_and_clearances': 'unresolved', 'assembly_motion': 'unresolved',
                 'source__language': 'en',
                 'source__locator': {'source_id': 'SRC-plot-1', 'physical_page': 7,
                                     'printed_page': 833, 'figure': 22,
                                     'passage': 'p:plot-1:axis-x', 'locator': 'Figure 22 horizontal axis'}}
        projected = public_annotations(value)
        self.assertEqual(projected['figure'], 22)
        for field in ('figure_role', 'source_scope', 'axis', 'axis_scope', 'source__language'):
            self.assertEqual(projected[field], value[field])
        private_fields = ('dimension_value_status', 'reference_line_role', 'specimen_relation',
                          'mating_face_datums', 'opposing_geometry_and_clearances', 'assembly_motion')
        self.assertTrue(all(field not in projected for field in private_fields))
        configured = {field: {'type':'string','visible':True} for field in private_fields}
        extended = public_annotations(value, configured)
        self.assertTrue(all(extended[field] == value[field] for field in private_fields))
        self.assertEqual(projected['source__locator'], value['source__locator'])


if __name__ == '__main__':
    unittest.main()
