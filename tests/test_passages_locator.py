"""Tests of the span locator of the item meta key source__locator in kb/passages.py (format docling)."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import passages  # noqa: E402


def item(index, label, text, meta=None, level=None):
    node = {"self_ref": f"#/texts/{index}", "parent": {"$ref": "#/body"}, "children": [], "content_layer": "body",
            "label": label, "prov": [], "orig": text, "text": text}
    if meta is not None:
        node["meta"] = meta
    if level is not None:
        node["level"] = level
    return node


class LocatorMetaTest(unittest.TestCase):
    def test_header_meta_key_gives_the_locator_and_a_header_without_it_keeps_the_item_reference(self):
        from docling_core.types.doc import DoclingDocument
        body = DoclingDocument(name="doc").model_dump(mode="json", by_alias=True)
        body["texts"] = [item(0, "section_header", "Part one", {passages.LOCATOR_META: 'grobbel {"nek":7}'}, 1),
                         item(1, "text", "Body of part one."),
                         item(2, "section_header", "Part two", level=1),
                         item(3, "text", "Body of part two.")]
        body["body"]["children"] = [{"$ref": node["self_ref"]} for node in body["texts"]]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "doc.json"
            DoclingDocument.model_validate(body).save_as_json(path)
            _, spans = passages.spans(path, "docling")
        self.assertEqual(passages.LOCATOR_META, "source__locator")
        self.assertEqual([(s["locator"], s["anchor"], s["key"]) for s in spans],
                         [('grobbel {"nek":7}', "#/texts/0", "#/texts/0"),
                          ("#/texts/2", "#/texts/2", "#/texts/2")])


if __name__ == "__main__":
    unittest.main()
