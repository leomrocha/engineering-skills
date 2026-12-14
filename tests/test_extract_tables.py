"""Tests of the readers of table sources in kb/extract.py (table_document): CSV, TSV, XLSX, XLS, Parquet, ClaML XML and
.tabs files. Each test writes its synthetic file at test time in a temporary folder."""
import json
import struct
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import acquire  # noqa: E402
import extract  # noqa: E402
import passages  # noqa: E402

CLAML = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE ClaML SYSTEM "ClaML.dtd">
<ClaML version="2.0.0">
  <Meta name="lang" value="xx"/>
  <Identifier authority="ORG" uid="7"/>
  <Title date="2030-01-01" name="QRX" version="7">Quarx classification 7</Title>
  <UsageKinds><UsageKind mark="+" name="plus"/></UsageKinds>
  <Modifier code="M1">
    <SubClass code="0"/>
    <Rubric kind="text"><Label xml:lang="xx">Modifier text</Label></Rubric>
  </Modifier>
  <ModifierClass modifier="M1" code="0">
    <SuperClass code="M1"/>
    <Rubric kind="preferred"><Label xml:lang="xx">zorp state</Label></Rubric>
  </ModifierClass>
  <Class code="Q1" kind="chapter">
    <SubClass code="Q10"/>
    <Rubric kind="preferred"><Label xml:lang="xx">Quarx chapter</Label></Rubric>
  </Class>
  <Class code="Q10" kind="category" usage="plus">
    <SuperClass code="Q1"/>
    <ModifiedBy code="M1" all="true"/>
    <ExcludeModifier code="M2"/>
    <Rubric kind="preferred"><Label xml:lang="xx">Blent<Term class="subscript">2</Term> fever</Label></Rubric>
    <Rubric kind="exclusion"><Label xml:lang="xx">grue fever<Reference class="in brackets" usage="plus">Q11</Reference></Label></Rubric>
    <Rubric kind="note"><Label xml:lang="xx"><Para>First part.</Para><Para>Second part.</Para></Label></Rubric>
  </Class>
  <Class code="Q11" kind="category">
    <SuperClass code="Q1"/>
  </Class>
</ClaML>
"""

TABS = ("<OID>;<Type fichier>;<Nom fichier>\n"
        "1.2.3;JDV;quarx.tabs\n"
        "<OID>;<Code>;<Libellé adapté> \n"
        "1.2.3.1;K1;Kappa one\n"
        "1.2.3.1;K2;Kappa two\n"
        "\n"
        "1.2.3.2;K3;Kappa three\n")


def biff_workbook(sheets):
    """Bytes of a raw BIFF8 workbook stream (no OLE2 container; xlrd reads such a file). sheets: [(name, [(row,
    column, value)])] with a text or a number as value."""
    def record(kind, data):
        return struct.pack("<HH", kind, len(data)) + data

    def text(value, width):
        return struct.pack("<B" if width == 1 else "<H", len(value)) + b"\x01" + value.encode("utf-16-le")

    def bof(kind):
        return record(0x0809, struct.pack("<HHHHII", 0x0600, kind, 0, 1997, 0, 6))

    streams = []
    for _, cells in sheets:
        rows = max(row for row, _, _ in cells) + 1
        columns = max(column for _, column, _ in cells) + 1
        body = bof(0x0010) + record(0x0200, struct.pack("<IIHHH", 0, rows, 0, columns, 0))
        for row, column, value in cells:
            if isinstance(value, str):
                body += record(0x0204, struct.pack("<HHH", row, column, 0) + text(value, 2))
            else:
                body += record(0x0203, struct.pack("<HHHd", row, column, 0, value))
        streams.append(body + record(0x000A, b""))
    head = bof(0x0005) + record(0x0022, struct.pack("<H", 0))
    offset = len(head) + sum(12 + 2 * len(name) for name, _ in sheets) + 4
    bounds = b""
    for (name, _), body in zip(sheets, streams):
        bounds += record(0x0085, struct.pack("<IBB", offset, 0, 0) + text(name, 1))
        offset += len(body)
    return head + bounds + record(0x000A, b"") + b"".join(streams)


def write_list(base, entries):
    listing = Path(base) / "sources.jsonl"
    acquire.write_source_list(listing, entries)
    return listing


class ExtractTablesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.src = self.tmp / "src"
        self.src.mkdir()
        self.out = self.tmp / "out"

    def run_main(self, names):
        listing = write_list(self.tmp, [dict(id=f"t{index}", path=f"src/{name}") for index, name in enumerate(names)])
        return extract.main(listing, self.out)

    def log_lines(self):
        path = self.out / extract.EXTRACT_LOG
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    def check(self, name, tables, locators, row_locator, row_lines):
        """Run main on the file src/NAME, then check the class, the table list, the locators (in document order), the
        text of one row and the keep rule of a second run. Returns the manifest entry."""
        manifest = self.run_main([name])
        self.assertEqual(self.log_lines(), [])
        entry = manifest["files"][0]
        self.assertEqual(entry["class"], "docling")
        self.assertEqual(entry["docling"], "docling/t0.json")
        document = self.out / entry["docling"]
        self.assertEqual(entry["docling_sha256"], extract.sha256_file(document))
        self.assertIn("docling-core", entry["tools"])
        self.assertEqual(entry["table"], [{"table": table, "rows": rows, "read": rows} for table, rows in tables])
        text, spans = passages.spans(document, "docling")
        found = [span["locator"] for span in spans]
        self.assertEqual(found[0], extract.TABLE_LOCATOR)
        self.assertEqual([locator for locator in found if locator in locators], locators)
        self.assertEqual(len(spans), 1 + len(tables) + sum(rows for _, rows in tables))
        row = next(span for span in spans if span["locator"] == row_locator)
        self.assertEqual(text[row["start"]:row["end"]].split("\n"), [row_locator] + row_lines + [""])
        data = json.loads(document.read_text())
        self.assertEqual(data["body"]["children"], [{"$ref": f"#/texts/{i}"} for i in range(len(data["texts"]))])
        before = (document.read_bytes(), document.stat().st_mtime_ns)
        second = self.run_main([name])
        self.assertEqual((second["extracted"], second["kept"]), ([], ["t0"]))
        self.assertEqual((document.read_bytes(), document.stat().st_mtime_ns), before)
        return entry

    def check_broken(self, name, data):
        """A broken file gets the invalid source mark with the reason read failed and no manifest entry."""
        (self.src / name).write_bytes(data)
        manifest = self.run_main([name])
        self.assertEqual(manifest["files"], [])
        lines = self.log_lines()
        self.assertEqual([(line["id"], line["status"]) for line in lines], [("t0", "invalid-source")])
        self.assertTrue(lines[0]["reason"].startswith("read failed: "), lines[0]["reason"])
        self.assertFalse((self.out / "docling" / "t0.json").exists())
        return lines[0]["reason"]

    def test_csv_reader_finds_the_separator_and_numbers_the_data_rows(self):
        (self.src / "quarx.csv").write_text("﻿code;label;;note\nA;Alpha;x;\n\nB;\"Beta; two\";;n\nC;Gamma\n",
                                            encoding="utf-8")
        entry = self.check("quarx.csv", [("quarx.csv", 3)],
                           ['quarx.csv {"row":1}', 'quarx.csv {"row":3}', 'quarx.csv {"row":4}'],
                           'quarx.csv {"row":3}', ["code: B", "label: Beta; two", "note: n"])
        self.assertEqual(entry["tools"]["csv"], extract.platform.python_version())
        text = (self.out / "docling" / "t0.json").read_text()
        self.assertIn("column 3: x", text)

    def test_tsv_reader_uses_the_tab_separator(self):
        (self.src / "quarx.tsv").write_text("code\tlabel\nA\tAlpha, first\nB\tBeta\n", encoding="utf-8")
        self.check("quarx.tsv", [("quarx.tsv", 2)], ['quarx.tsv {"row":1}', 'quarx.tsv {"row":2}'],
                   'quarx.tsv {"row":1}', ["code: A", "label: Alpha, first"])

    def test_broken_csv_and_tsv_files_get_the_invalid_source_mark(self):
        self.check_broken("broken.csv", b"code,label\nA,\xff\xfe\n")
        (self.out / extract.EXTRACT_LOG).unlink()
        self.check_broken("broken.tsv", b"code\tlabel\nA\t\xc3\n")

    def test_xlsx_reader_gives_one_table_per_sheet_with_the_sheet_row_numbers(self):
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Feuil A"
        sheet.append([])
        sheet.append(["code", "date", None])
        sheet.append(["A", datetime(2030, 1, 2), 5])
        sheet.append([])
        sheet.append(["B", None, 2.5])
        other = book.create_sheet("Feuil B")
        other.append(["only"])
        book.save(self.src / "quarx.xlsx")
        entry = self.check("quarx.xlsx", [("Feuil A", 2), ("Feuil B", 0)],
                           ['Feuil A {"row":3}', 'Feuil A {"row":5}', "Feuil B"],
                           'Feuil A {"row":3}', ["code: A", "date: 2030-01-02T00:00:00", "column 3: 5"])
        self.assertEqual(entry["tools"]["openpyxl"], openpyxl.__version__)

    def test_broken_xlsx_file_gets_the_invalid_source_mark(self):
        self.check_broken("broken.xlsx", b"PK\x03\x04 no workbook")

    def test_xlsx_reader_reads_the_worksheets_and_notes_a_chartsheet(self):
        import openpyxl
        from openpyxl.chart import BarChart, Reference
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Data"
        for row in (["code", "value"], ["A", 1], ["B", 2]):
            sheet.append(row)
        chart = BarChart()
        chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        book.create_chartsheet("Chart").add_chart(chart)
        book.save(self.src / "quarx.xlsx")
        self.check("quarx.xlsx", [("Data", 2)], ['Data {"row":2}', 'Data {"row":3}'], 'Data {"row":2}',
                   ["code: A", "value: 1"])
        document = json.loads((self.out / "docling" / "t0.json").read_text())
        self.assertIn("not read: chartsheet Chart", document["texts"][1]["text"].split("\n"))

    def test_xls_reader_reads_a_biff8_workbook_with_the_sheet_row_numbers(self):
        (self.src / "quarx.xls").write_bytes(biff_workbook([
            ("Feuil A", [(0, 0, "code"), (0, 1, "value"), (1, 0, "A"), (1, 1, 5.0), (3, 0, "B"), (3, 1, 2.5)]),
            ("Feuil B", [(0, 0, "only")])]))
        entry = self.check("quarx.xls", [("Feuil A", 2), ("Feuil B", 0)],
                           ['Feuil A {"row":2}', 'Feuil A {"row":4}', "Feuil B"],
                           'Feuil A {"row":4}', ["code: B", "value: 2.5"])
        self.assertIn("xlrd", entry["tools"])

    def test_xls_cell_text_converts_each_cell_type(self):
        import xlrd
        from xlrd.sheet import Cell
        self.assertIsNone(extract._xls_cell_text(Cell(xlrd.XL_CELL_EMPTY, ""), 0))
        self.assertIsNone(extract._xls_cell_text(Cell(xlrd.XL_CELL_BLANK, ""), 0))
        self.assertEqual(extract._xls_cell_text(Cell(xlrd.XL_CELL_TEXT, "Alpha"), 0), "Alpha")
        self.assertEqual(extract._xls_cell_text(Cell(xlrd.XL_CELL_NUMBER, 5.0), 0), "5")
        self.assertEqual(extract._xls_cell_text(Cell(xlrd.XL_CELL_NUMBER, 2.5), 0), "2.5")
        self.assertEqual(extract._xls_cell_text(Cell(xlrd.XL_CELL_DATE, 45658.5), 0), "2025-01-01T12:00:00")
        self.assertEqual(extract._xls_cell_text(Cell(xlrd.XL_CELL_BOOLEAN, 1), 0), "TRUE")
        self.assertEqual(extract._xls_cell_text(Cell(xlrd.XL_CELL_ERROR, 0x07), 0), "#DIV/0!")

    def test_broken_xls_file_gets_the_invalid_source_mark(self):
        self.check_broken("broken.xls", b"no workbook bytes")

    def test_parquet_reader_reads_each_batch_and_puts_the_schema_into_the_table_header(self):
        import pyarrow
        import pyarrow.parquet as parquet
        table = pyarrow.table({"code": ["A", "B", None, "D", "E"], "depth": [1, 2, None, 4, 5],
                               "names": [["a1", "a2"], [], None, ["d"], ["e"]]})
        parquet.write_table(table, self.src / "quarx.parquet")
        with mock.patch.object(extract, "DATABASE_BATCH_ROWS", 2):
            entry = self.check("quarx.parquet", [("quarx.parquet", 5)],
                               ['quarx.parquet {"row":1}', 'quarx.parquet {"row":3}', 'quarx.parquet {"row":5}'],
                               'quarx.parquet {"row":1}', ["code: A", "depth: 1", 'names: ["a1", "a2"]'])
        self.assertEqual(entry["tools"]["pyarrow"], pyarrow.__version__)
        text, spans = passages.spans(self.out / "docling" / "t0.json", "docling")
        header = next(span for span in spans if span["locator"] == "quarx.parquet")
        self.assertIn("depth: int64", text[header["start"]:header["end"]])
        empty = next(span for span in spans if span["locator"] == 'quarx.parquet {"row":3}')
        self.assertEqual(text[empty["start"]:empty["end"]], 'quarx.parquet {"row":3}\n')

    def test_broken_parquet_file_gets_the_invalid_source_mark(self):
        self.check_broken("broken.parquet", b"PAR1 no row group PAR1")

    def test_claml_reader_gives_the_modifier_modifierclass_and_class_tables(self):
        (self.src / "quarx.xml").write_text(CLAML, encoding="utf-8")
        entry = self.check("quarx.xml", [("Modifier", 1), ("ModifierClass", 1), ("Class", 3)],
                           ['Modifier {"code":"M1"}', 'ModifierClass {"modifier":"M1","code":"0"}',
                            'Class {"code":"Q10"}'],
                           'Class {"code":"Q10"}',
                           ["kind: category", "usage: plus", "SuperClass: Q1", "ModifiedBy: M1", "ExcludeModifier: M2",
                            "Rubric preferred (xx): Blent2 fever", "Rubric exclusion (xx): grue fever (Q11+)",
                            "Rubric note (xx): First part. Second part."])
        self.assertIn("xml.etree.ElementTree", entry["tools"])
        document = json.loads((self.out / "docling" / "t0.json").read_text())
        summary = document["texts"][1]["text"].split("\n")
        self.assertIn("Title: Quarx classification 7 (date 2030-01-01, name QRX, version 7)", summary)
        self.assertIn("Meta lang: xx", summary)

    def test_xml_file_without_the_claml_root_is_unsupported(self):
        (self.src / "other.xml").write_text("<root><Class code='A'/></root>", encoding="utf-8")
        manifest = self.run_main(["other.xml"])
        entry = manifest["files"][0]
        self.assertEqual((entry["class"], entry["class_reason"], entry["docling"]),
                         ("unsupported", "no ClaML root element", None))

    def test_xml_file_with_an_entity_declaration_and_without_the_claml_root_is_unsupported(self):
        (self.src / "other.xml").write_bytes(b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY e "x">]><r>&e;</r>')
        manifest = self.run_main(["other.xml"])
        self.assertEqual(self.log_lines(), [])
        entry = manifest["files"][0]
        self.assertEqual((entry["class"], entry["class_reason"]), ("unsupported", "no ClaML root element"))

    def test_claml_reader_adds_the_row_number_when_a_code_repeats_or_is_missing(self):
        (self.src / "quarx.xml").write_text('<ClaML version="2"><Class code="A"/><Class code="A"/><Class/>'
                                            '<Modifier code="M1"/></ClaML>', encoding="utf-8")
        self.check("quarx.xml", [("Modifier", 1), ("ModifierClass", 0), ("Class", 3)],
                   ['Modifier {"code":"M1"}', 'Class {"code":"A","row":1}', 'Class {"code":"A","row":2}',
                    'Class {"code":null,"row":3}'],
                   'Class {"code":"A","row":2}', [])

    def test_broken_claml_file_and_an_entity_declaration_get_the_invalid_source_mark(self):
        self.check_broken("broken.xml", CLAML[:CLAML.index("<Class code=\"Q11\"")].encode("utf-8"))
        (self.out / extract.EXTRACT_LOG).unlink()
        reason = self.check_broken("entity.xml", b'<?xml version="1.0"?><!DOCTYPE ClaML [<!ENTITY e "x">]>'
                                                 b'<ClaML><Class code="A">&e;</Class></ClaML>')
        self.assertIn("entity", reason)

    def test_earlier_unsupported_table_entry_without_class_reason_gets_a_new_read(self):
        (self.src / "quarx.csv").write_text("code\nA\n", encoding="utf-8")
        self.run_main(["quarx.csv"])
        manifest = extract.read_manifest(self.out)
        entry = manifest["files"][0]
        for key in ("docling", "docling_sha256", "table", "tools"):
            entry.pop(key)
        entry["class"] = "unsupported"
        extract.write_json(self.out / "manifest.json", manifest, 2)
        again = self.run_main(["quarx.csv"])
        self.assertEqual((again["extracted"], again["kept"]), (["t0"], []))
        self.assertEqual(again["files"][0]["class"], "docling")

    def test_output_write_error_gets_the_reason_table_output_failed(self):
        (self.src / "quarx.csv").write_text("code\nA\n", encoding="utf-8")

        class Full:
            def write(self, text):
                raise OSError(28, "No space left on device")

        with mock.patch.object(extract, "_publish", lambda target, write: write(Full())):
            manifest = self.run_main(["quarx.csv"])
        self.assertEqual(manifest["files"], [])
        reason = self.log_lines()[0]["reason"]
        self.assertTrue(reason.startswith("table output failed: "), reason)
        self.assertIn("No space left on device", reason)

    def test_csv_row_number_counts_csv_records(self):
        (self.src / "m.csv").write_text('a,b\n1,"x\ny"\n2,z\n', encoding="utf-8")
        self.check("m.csv", [("m.csv", 2)], ['m.csv {"row":1}', 'm.csv {"row":2}'], 'm.csv {"row":2}',
                   ["a: 2", "b: z"])

    def test_json_sources_are_unsupported(self):
        (self.src / "rules.json").write_text('{"name": "example"}', encoding="utf-8")
        (self.src / "broken.json").write_text('{"name":', encoding="utf-8")

        manifest = self.run_main(["rules.json", "broken.json"])

        self.assertEqual([(entry["file"], entry["class"], entry["docling"]) for entry in manifest["files"]],
                         [("rules.json", "unsupported", None), ("broken.json", "unsupported", None)])
        self.assertTrue(all("rows" not in entry for entry in manifest["files"]))

    def test_tabs_reader_gives_the_file_and_codes_blocks(self):
        (self.src / "quarx.tabs").write_text(TABS, encoding="utf-8")
        entry = self.check("quarx.tabs", [("file", 1), ("codes", 3)],
                           ['file {"row":1}', 'codes {"code":"K1"}', 'codes {"code":"K3"}'],
                           'codes {"code":"K2"}', ["OID: 1.2.3.1", "Code: K2", "Libellé adapté: Kappa two"])
        self.assertIn("python", entry["tools"])

    def test_tabs_reader_adds_the_row_number_when_a_code_repeats_and_names_later_blocks(self):
        (self.src / "quarx.tabs").write_text(TABS.replace("K3", "K1") + "<Name>\nlast\n", encoding="utf-8")
        self.check("quarx.tabs", [("file", 1), ("codes", 3), ("block 3", 1)],
                   ['codes {"code":"K1","row":1}', 'codes {"code":"K1","row":3}', 'block 3 {"row":1}'],
                   'block 3 {"row":1}', ["Name: last"])

    def test_broken_tabs_file_gets_the_invalid_source_mark(self):
        self.check_broken("broken.tabs", "1.2.3;row before the header\n<OID>\n".encode("utf-8"))

    def test_row_failure_keeps_the_previous_file_and_a_second_run_reads_the_source_again(self):
        (self.src / "quarx.csv").write_text("code\nA\nB\nC\n", encoding="utf-8")
        target = self.out / "docling" / "t0.json"
        target.parent.mkdir(parents=True)
        target.write_text('{"previous":true}')
        original = extract._row_locator

        def fail(table, key, values):
            if values == [2]:
                raise OSError("interrupted")
            return original(table, key, values)

        with mock.patch.object(extract, "_row_locator", fail):
            manifest = self.run_main(["quarx.csv"])
        self.assertEqual(manifest["files"], [])
        self.assertEqual(json.loads(target.read_text()), {"previous": True})
        self.assertIn("read failed: table quarx.csv, 1 of 3 rows: interrupted", self.log_lines()[0]["reason"])
        manifest = self.run_main(["quarx.csv"])
        self.assertEqual(manifest["extracted"], ["t0"])
        self.assertEqual(manifest["files"][0]["table"], [{"table": "quarx.csv", "rows": 3, "read": 3}])

    def test_keep_rule_reads_again_a_table_entry_with_fewer_rows_read_than_rows(self):
        (self.src / "quarx.tsv").write_text("code\nA\nB\n", encoding="utf-8")
        self.run_main(["quarx.tsv"])
        manifest = extract.read_manifest(self.out)
        manifest["files"][0]["table"][0]["read"] = 1
        extract.write_json(self.out / "manifest.json", manifest, 2)
        again = self.run_main(["quarx.tsv"])
        self.assertEqual((again["extracted"], again["kept"]), (["t0"], []))
        self.assertEqual(again["files"][0]["table"], [{"table": "quarx.tsv", "rows": 2, "read": 2}])

    def test_entry_class_of_a_table_suffix_reads_no_file(self):
        for name in ("a.csv", "b.TSV", "c.xlsx", "d.xls", "e.parquet", "f.tabs", "g.xml"):
            self.assertEqual(extract.entry_class(self.tmp / "missing" / name), "docling")


if __name__ == "__main__":
    unittest.main()
