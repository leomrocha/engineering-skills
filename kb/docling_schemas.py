"""Write the item schema file docling-items.json of the PDF agent prompts from the installed docling-core.

Command: uv run python -B kb/docling_schemas.py --out skills/knowledge-curation/agents
The file holds the JSON schema of one item of the lists texts, tables or pictures of a DoclingDocument: the pydantic
models_json_schema of TextItem, TableItem, TableData, TableCell, PictureItem, ProvenanceItem, BoundingBox and
RefItem, the enumeration DocItemLabel and each model that these models reference. The key docling_core_version holds
the version of the installed docling-core. The prompts skills/knowledge-curation/agents/pdf.md and pdf-recovery.md
name the file. Run the command again after an update of docling-core.
"""
import argparse
import importlib.metadata
import json
from pathlib import Path

ITEMS_FILE = 'docling-items.json'


def items_schema():
    """The JSON schema of one DoclingDocument item, from the installed docling-core."""
    from docling_core.types.doc import (BoundingBox, DocItemLabel, PictureItem, ProvenanceItem, RefItem, TableCell,
                                        TableData, TableItem, TextItem)
    from pydantic import TypeAdapter
    from pydantic.json_schema import models_json_schema
    version = importlib.metadata.version('docling-core')
    models = [TextItem, TableItem, TableData, TableCell, PictureItem, ProvenanceItem, BoundingBox, RefItem]
    _, reduced = models_json_schema([(model, 'validation') for model in models], ref_template='#/$defs/{model}')
    reduced['$defs']['DocItemLabel'] = TypeAdapter(DocItemLabel).json_schema()
    return {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'title': 'DoclingDocument items',
        '$comment': (f'Written from docling-core {version} by pydantic models_json_schema. '
                     '$defs holds TextItem, TableItem, TableData, TableCell, PictureItem, ProvenanceItem, '
                     'BoundingBox, RefItem, DocItemLabel and each model that these models reference.'),
        'docling_core_version': version,
        'description': 'One item of the lists texts, tables or pictures of a DoclingDocument.',
        'anyOf': [{'$ref': '#/$defs/TextItem'}, {'$ref': '#/$defs/TableItem'}, {'$ref': '#/$defs/PictureItem'}],
        '$defs': dict(sorted(reduced['$defs'].items())),
    }


def write(out_dir):
    """Write OUT/docling-items.json. Returns the path."""
    target = Path(out_dir) / ITEMS_FILE
    target.write_text(json.dumps(items_schema(), indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True, help='folder of the schema file')
    print(write(parser.parse_args().out))
