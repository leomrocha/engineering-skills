"""Tests of the readers of table sources in kb/extract.py (table_rows): CSV, TSV, XLSX, XLS, Parquet, ClaML XML,
JSON and .tabs files. Each reader writes a row file OUT/rows/ID.jsonl and no DoclingDocument file. Each test
writes its synthetic file at test time in a temporary folder."""
import json
import struct
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import acquire  # noqa: E402
import extract  # noqa: E402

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
        """The lines of OUT/extract-log.jsonl with the invalid source mark, as dicts in file order."""
        path = self.out / extract.EXTRACT_LOG
        lines = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
        return [line for line in lines if line["status"] == "invalid-source"]

    def rows(self):
        """The lines of the row file OUT/rows/t0.jsonl as dicts."""
        return list(extract.read_row_file(self.out / "rows" / "t0.jsonl"))

    def check(self, name, tables, locators, row_locator, row_lines):
        """Run main on the file src/NAME, then check the class, the row file, the absence of a DoclingDocument file,
        the table list, the locators (in file order), the columns of one row and the keep rule of a second run.
        row_lines: the lines COLUMN: VALUE of the row. Returns the manifest entry."""
        manifest = self.run_main([name])
        self.assertEqual(self.log_lines(), [])
        entry = manifest["files"][0]
        self.assertEqual(entry["class"], "structured")
        self.assertIsNone(entry["docling"])
        self.assertNotIn("docling_sha256", entry)
        self.assertFalse((self.out / "docling" / "t0.json").exists())
        self.assertEqual(entry["rows"], "rows/t0.jsonl")
        row_file = self.out / entry["rows"]
        self.assertEqual(entry["rows_sha256"], extract.sha256_file(row_file))
        self.assertNotIn("docling-core", entry["tools"])
        self.assertEqual([{key: table[key] for key in ("table", "rows", "read")} for table in entry["table"]],
                         [{"table": table, "rows": rows, "read": rows} for table, rows in tables])
        lines = self.rows()
        self.assertTrue(all(sorted(line) == ["columns", "locator", "table"] for line in lines))
        found = [line["locator"] for line in lines]
        self.assertEqual([locator for locator in found if locator in locators], locators)
        self.assertEqual(len(lines), sum(rows for _, rows in tables))
        self.assertEqual([line["table"] for line in lines],
                         [table for table, rows in tables for _ in range(rows)])
        row = next(line for line in lines if line["locator"] == row_locator)
        self.assertEqual(row["columns"], [line.split(": ", 1) for line in row_lines])
        before = (row_file.read_bytes(), row_file.stat().st_mtime_ns)
        second = self.run_main([name])
        self.assertEqual((second["extracted"], second["kept"]), ([], ["t0"]))
        self.assertEqual((row_file.read_bytes(), row_file.stat().st_mtime_ns), before)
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
        self.assertFalse((self.out / "rows" / "t0.jsonl").exists())
        return lines[0]["reason"]

    def test_csv_reader_finds_the_separator_and_numbers_the_data_rows(self):
        (self.src / "quarx.csv").write_text("﻿code;label;;note\nA;Alpha;x;\n\nB;\"Beta; two\";;n\nC;Gamma\n",
                                            encoding="utf-8")
        entry = self.check("quarx.csv", [("quarx.csv", 3)],
                           ['quarx.csv {"row":1}', 'quarx.csv {"row":3}', 'quarx.csv {"row":4}'],
                           'quarx.csv {"row":3}', ["code: B", "label: Beta; two", "note: n"])
        self.assertEqual(entry["tools"]["csv"], extract.platform.python_version())
        self.assertIn(["column 3", "x"], self.rows()[0]["columns"])

    def test_tsv_reader_uses_the_tab_separator(self):
        (self.src / "quarx.tsv").write_text("code\tlabel\nA\tAlpha, first\nB\tBeta\n", encoding="utf-8")
        self.check("quarx.tsv", [("quarx.tsv", 2)], ['quarx.tsv {"row":1}', 'quarx.tsv {"row":2}'],
                   'quarx.tsv {"row":1}', ["code: A", "label: Alpha, first"])

    def reader_lines(self):
        """The (record, reason) of the lines of the error document of step extract for the source t0."""
        path = self.out / "errors.jsonl"
        lines = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
        return [(line["record"], line["reason"]) for line in lines if line["source"] == "t0"]

    def read(self, name, data):
        """Write src/NAME, run the extraction, and return (rows as dicts, gap texts). Each gap stands in the manifest, in
        the error document and in the text that the command prints."""
        (self.src / name).write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        manifest = self.run_main([name])
        self.assertEqual(self.log_lines(), [])
        gaps = manifest["files"][0].get("source_gaps", [])
        self.assertEqual(self.reader_lines(), [("content", gap) for gap in gaps])
        printed = "\n".join(extract.report_lines(manifest))
        for gap in gaps:
            self.assertIn(f"source t0, content: {gap}", printed)
        self.assertNotIn("your", printed.lower().split())
        return [dict(row["columns"]) for row in self.rows()], gaps

    def test_open_quotation_mark_takes_no_later_row(self):
        table = 'code{0}desc{0}n\nA{0}x{0}1\nB{0}"3/4 in valve{0}2\nC{0}y{0}3\nD{0}z{0}4\n'
        for name, separator in (("a.csv", ","), ("a.tsv", "\t")):
            with self.subTest(name=name):
                rows, gaps = self.read(name, table.format(separator))
                self.assertEqual([(row["code"], row["n"]) for row in rows],
                                 [("A", "1"), ("B", "2"), ("C", "3"), ("D", "4")])
                self.assertEqual(rows[1]["desc"], '"3/4 in valve')
                self.assertEqual(len(gaps), 1)
                self.assertIn("no mark closes it by the rules of CSV (lines: 3)", gaps[0])

    def test_open_quotation_mark_keeps_the_quoted_cells_of_later_rows(self):
        rows, gaps = self.read("a.csv", 'code,desc,n\nB,"3/4 in, brass,2\nC,"a, b",3\nD,"e\nf",4\n')
        self.assertEqual(rows[1:], [{"code": "C", "desc": "a, b", "n": "3"}, {"code": "D", "desc": "e\nf", "n": "4"}])
        self.assertIn("the header has 3 cells", gaps[0])
        self.assertIn("line 2: 4", gaps[0])

    def test_two_open_marks_that_close_each_other_give_one_row_and_a_gap(self):
        rows, gaps = self.read("a.csv", 'code,desc,n\nB,"3/4 in valve,2\nC,y,3\nD,pipe 5",4\nE,w,5\n')
        self.assertEqual([row["code"] for row in rows], ["B", "E"])
        self.assertIn("D,pipe 5", rows[0]["desc"])
        self.assertIn("(lines: 2-4)", gaps[0])
        self.assertIn("the source does not show if the later lines are rows", gaps[0])

    def test_text_after_a_closing_mark_keeps_the_row_and_gives_a_gap(self):
        rows, gaps = self.read("a.csv", 'code,desc,n\nA,"M10, steel" bolt,1\nB,"one\nsays "hi" there",2\nC,z,3\n')
        self.assertEqual([row["code"] for row in rows], ["A", "B", "C"])
        self.assertEqual(rows[0]["desc"], "M10, steel bolt")
        self.assertIn("(lines: 2-4)", gaps[0])
        self.assertIn("each of these line ranges gives one row: 3-4", gaps[0])

    def test_two_open_marks_and_one_more_separator_keep_both_rows(self):
        rows, gaps = self.read("a.csv", 'code,desc,n\nA,x,1\nB,"3/4 in, valve,2\nC,"1/2 in valve,3\nD,z,4\n')
        self.assertEqual([row["code"] for row in rows], ["A", "B", "C", "D"])
        self.assertEqual((rows[2]["n"], list(rows[1].values())), ("3", ["B", '"3/4 in', " valve", "2"]))
        self.assertIn("(lines: 3-4)", gaps[0])
        self.assertIn("can stand in a wrong column: line 3: 4", gaps[0])

    def test_parts_of_an_open_cell_are_named_with_their_lines(self):
        rows, gaps = self.read("a.csv", 'code,desc,n\nB,"line one\nline "two" three\nline four",2\nC,y,3\n')
        self.assertEqual(rows[-1], {"code": "C", "desc": "y", "n": "3"})
        self.assertIn("they can be parts of the open cell", gaps[0])
        self.assertTrue(gaps[0].endswith("line 3: 1, line 4: 2"), gaps[0])

    def test_correct_cell_of_two_lines_gives_no_gap(self):
        rows, gaps = self.read("a.csv", 'code,desc,n\nB,"a\nb",2\nC,z,3\n')
        self.assertEqual((rows[0]["desc"], len(rows), gaps), ("a\nb", 2, []))

    def test_bytes_outside_utf8_keep_the_rows_and_give_a_gap(self):
        rows, gaps = self.read("a.csv", "code,d\nA,20 µm\nB,5 °C\n".encode() + b"C,\xe9\n")
        self.assertEqual([row["d"] for row in rows], ["20 µm", "5 °C", "é"])
        self.assertIn("(bytes: 1, lines: 4)", gaps[0])
        self.assertIn("read other signs as UTF-8 (lines: 2-3)", gaps[0])
        rows, gaps = self.read("b.tsv", b"code\tlabel\nA\t\xc3\nB\tz\n")
        self.assertEqual([row["label"] for row in rows], ["Ã", "z"])
        self.assertEqual(len(gaps), 1)

    def test_cell_above_the_field_limit_of_csv_stays_whole(self):
        import csv
        limit = csv.field_size_limit()
        rows, gaps = self.read("a.csv", "code,d\nA," + "x" * 200000 + "\nB,z\n")
        self.assertEqual((len(rows[0]["d"]), rows[1]["d"], gaps), (200000, "z", []))
        self.assertEqual(csv.field_size_limit(), limit)

    def test_json_value_outside_the_number_range_keeps_the_other_records(self):
        for name, text in (("nan.json", "NaN"), ("big.json", "1e999"), ("minus.json", "-Infinity")):
            with self.subTest(name=name):
                rows, gaps = self.read(name, '[{"code":"A","v":1},{"code":"B","v":%s},{"code":"C","v":3}]' % text)
                self.assertEqual([row["v"] for row in rows], ["1", text, "3"])
                self.assertIn(f"the value {text} ", gaps[0])
                self.assertIn("[2].v", gaps[0])

    def test_json_half_surrogate_pair_keeps_the_other_records(self):
        rows, gaps = self.read("s.json", r'[{"code":"A","v":"\ud83d\ude00"},{"code":"B","v":"\ud800"},'
                                         r'{"code":"C","v":"\\ud800"}]')
        self.assertEqual([row["v"] for row in rows], ["\U0001f600", "\\ud800", "\\ud800"])
        self.assertEqual(len(gaps), 1)
        self.assertIn("(lines: 1)", gaps[0])

    def test_json_integers_keep_the_text_of_the_source(self):
        large = "9" * 5000
        rows, gaps = self.read("a.json", '[{"a": -0, "b": 7}, {"a": %s}, {"a": 3}]' % large)
        self.assertEqual([row["a"] for row in rows], ["-0", large, "3"])
        self.assertEqual(rows[0]["b"], "7")
        self.assertEqual(len(gaps), 1)
        self.assertIn("outside the range of a 64-bit number", gaps[0])

    def test_json_numbers_keep_the_text_of_the_source(self):
        rows, gaps = self.read("n.json", '[{"a": 0.12345678901234567890123, "b": 10.50, "c": 1E3, "d": 7, '
                                         '"list": [10.50, {"x": 2.0}]}]')
        self.assertEqual(rows, [{"a": "0.12345678901234567890123", "b": "10.50", "c": "1E3", "d": "7",
                                 "list": '[10.50, {"x": 2.0}]'}])
        self.assertEqual(gaps, [])

    def test_repeated_title_gets_its_position(self):
        self.read("a.csv", "code,min,unit,max,unit\nA,1,mm,2,in\n")
        self.assertEqual(self.rows()[0]["columns"], [["code", "A"], ["min", "1"], ["unit", "mm"], ["max", "2"],
                                                     ["unit (column 5)", "in"]])
        self.assertEqual(len(set(extract._column_names(["a", "a", "a (column 2)"]))), 3)
        self.assertEqual(extract._column_names(["a (column 2)", None, "b"]), ["a (column 2)", "column 2", "b"])

    def test_manifest_lists_the_titles_of_a_column_without_a_value(self):
        self.read("a.csv", 'code,"Length, mm"\nA,\nB,\n')
        self.assertEqual(extract.read_manifest(self.out)["files"][0]["table"][0]["columns"], ["code", "Length, mm"])

    def test_another_reader_revision_or_encoding_reads_the_source_again(self):
        self.read("a.csv", "code,d\nA,5 µm\n".encode("cp1252"))
        self.assertEqual(self.run_main(["a.csv"])["kept"], ["t0"])
        manifest = extract.read_manifest(self.out)
        del manifest["files"][0]["reader"]
        extract.write_json(self.out / "manifest.json", manifest, 2)
        self.assertEqual(self.run_main(["a.csv"])["extracted"], ["t0"])
        listing = write_list(self.tmp, [dict(id="t0", path="src/a.csv", encoding="windows-1252")])
        manifest = extract.main(listing, self.out)
        self.assertEqual((manifest["extracted"], "source_gaps" in manifest["files"][0]), (["t0"], False))
        self.assertEqual(extract.main(listing, self.out)["kept"], ["t0"])

    def workbook(self, rows, edit=None, **options):
        """Save src/x.xlsx with the rows of one sheet S; edit(sheet) changes it."""
        import openpyxl
        book = openpyxl.Workbook(**options)
        sheet = book.create_sheet("S") if options else book.active
        sheet.title = "S"
        for row in rows:
            sheet.append(row)
        if edit:
            edit(sheet)
        book.save(self.src / "x.xlsx")
        return (self.src / "x.xlsx").read_bytes()

    def change_sheet(self, data, pattern, text):
        """The bytes of the workbook data with pattern replaced by text in the sheet XML."""
        import io
        import re
        import zipfile
        target = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(target, "w") as archive:
            for info in source.infolist():
                content = source.read(info)
                if info.filename == "xl/worksheets/sheet1.xml":
                    content, count = re.subn(pattern, text, content)
                    self.assertGreater(count, 0)
                archive.writestr(info, content)
        return target.getvalue()

    def test_xlsx_formula_without_a_stored_result_keeps_its_text(self):
        data = self.workbook([["code", "b", "total"], ["A", 2, "=B2*2"], ["B", 3, "=B3*2"]])
        rows, gaps = self.read("x.xlsx", data)
        self.assertEqual(rows, [{"code": "A", "b": "2", "total (formula)": "=B2*2"},
                                {"code": "B", "b": "3", "total (formula)": "=B3*2"}])
        self.assertEqual(len(gaps), 1)
        self.assertIn("sheet S", gaps[0])
        self.assertIn("C2, C3", gaps[0])
        self.assertIn("the values of these cells are unknown", gaps[0])
        self.assertIn("total (formula)", extract.read_manifest(self.out)["files"][0]["table"][0]["columns"])

    def test_xlsx_formula_with_a_stored_result_gives_the_result(self):
        data = self.workbook([["code", "total", "note"], ["A", "=1+1", '=""']])
        data = self.change_sheet(data, rb"<f>1\+1</f><v></v>", b"<f>1+1</f><v>2</v>")
        data = self.change_sheet(data, rb'<c r="C2"[^>]*><f>""</f><v></v></c>',
                                 b'<c r="C2" t="str"><f>""</f><v></v></c>')
        self.assertEqual(self.read("x.xlsx", data), ([{"code": "A", "total": "2"}], []))

    def test_xlsx_array_formula_and_data_table_name_their_range(self):
        from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

        def edit(sheet):
            sheet["B2"] = ArrayFormula("B2:B3", "=A2:A3*2")
            sheet["C2"] = DataTableFormula("C2:C3", r1="A1")
        data = self.workbook([["n", "twice", "table"], [1], [2]], edit)
        rows, gaps = self.read("x.xlsx", data)
        self.assertEqual(rows[0]["twice (formula)"], "=A2:A3*2 (array formula of B2:B3)")
        self.assertEqual(rows[0]["table (formula)"], "data table of C2:C3, input cells A1")
        self.assertIn("B2:B3, C2:C3", gaps[0])
        first = extract.read_manifest(self.out)["files"][0]["rows_sha256"]
        (self.out / "rows" / "t0.jsonl").unlink()
        self.assertEqual(self.run_main(["x.xlsx"])["files"][0]["rows_sha256"], first)

    def test_xlsx_rows_outside_the_stated_range_stay(self):
        rows = [["code", "v"], ["A", 1], ["B", 2], ["C", 3]]
        data = self.change_sheet(self.workbook(rows), rb'<dimension ref="[^"]*"', b'<dimension ref="A1"')
        found, gaps = self.read("x.xlsx", data)
        self.assertEqual(([row["code"] for row in found], gaps), (["A", "B", "C"], []))
        notes = extract.read_manifest(self.out)["files"][0]["notes"]
        self.assertEqual(notes, ["sheet S: the file states A1 as the last cell; the reader read the values up to B4"])

    def test_xlsx_without_a_stated_range_gives_each_row_and_no_note(self):
        data = self.workbook([["code"], ["A"], ["B"]], write_only=True)
        found, gaps = self.read("x.xlsx", data)
        self.assertEqual(([row["code"] for row in found], gaps), (["A", "B"], []))
        self.assertEqual(extract.read_manifest(self.out)["files"][0]["notes"], [])

    def test_xlsx_unit_of_a_format_and_a_comment_stay_beside_the_value(self):
        from openpyxl.comments import Comment

        def edit(sheet):
            sheet["B2"].number_format, sheet["C2"].number_format = '0.0" mm"', "0%"
            sheet["E2"].number_format = '_-* #,##0.00_-;-* #,##0.00_-;_-* "-"??_-'
            sheet["B2"].comment = Comment("valid only below 40 C", "x")
            sheet["B1"].comment = Comment("measured at 20 C", "x")
        data = self.workbook([["code", "len", "share", "day", "plain"], ["A", 12.5, 0.05, datetime(2030, 1, 2), 3]], edit)
        rows, gaps = self.read("x.xlsx", data)
        self.assertEqual(rows, [{"code": "A", "len": "12.5", "len (format)": '0.0" mm"',
                                 "len (comment)": "valid only below 40 C", "share": "0.05", "share (format)": "0%",
                                 "day": "2030-01-02T00:00:00", "plain": "3"}])
        self.assertEqual(gaps, [])
        self.assertIn("comment of the cell B1: measured at 20 C",
                      extract.read_manifest(self.out)["files"][0]["table"][0]["header"])

    def test_format_text_finds_a_unit_and_leaves_plain_formats_out(self):
        for shown in ('0.0" mm"', "0%", "0.0\\m", "[$€-407]0.00", "$#,##0.00", '0" °C";[Red]-0" °C"'):
            self.assertEqual(extract._format_text(shown), shown)
        for plain in (None, "General", "0.00", "#,##0", "0.00E+00", '_-* "-"??_-', "[Red]0.0"):
            self.assertIsNone(extract._format_text(plain))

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
                           ['Feuil A {"row":3}', 'Feuil A {"row":5}'],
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
        self.assertIn("not read: chartsheet Chart", extract.read_manifest(self.out)["files"][0]["notes"])

    def test_xls_reader_reads_a_biff8_workbook_with_the_sheet_row_numbers(self):
        (self.src / "quarx.xls").write_bytes(biff_workbook([
            ("Feuil A", [(0, 0, "code"), (0, 1, "value"), (1, 0, "A"), (1, 1, 5.0), (3, 0, "B"), (3, 1, 2.5)]),
            ("Feuil B", [(0, 0, "only")])]))
        entry = self.check("quarx.xls", [("Feuil A", 2), ("Feuil B", 0)],
                           ['Feuil A {"row":2}', 'Feuil A {"row":4}'],
                           'Feuil A {"row":4}', ["code: B", "value: 2.5"])
        self.assertIn("xlrd", entry["tools"])

    def test_xls_unit_of_a_format_and_a_comment_stay_beside_the_value(self):
        import xlrd
        from xlrd.sheet import Cell
        number, text = xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_TEXT
        cells = [[Cell(text, "code"), Cell(text, "len")], [Cell(text, "A"), Cell(number, 12.5)]]
        sheet = types.SimpleNamespace(
            nrows=2, row=lambda index: cells[index], cell_xf_index=lambda row, column: column,
            cell_note_map={(1, 1): types.SimpleNamespace(text="at 20 C")})
        formats = {5: types.SimpleNamespace(format_str='0.0" mm"'), 0: types.SimpleNamespace(format_str="General")}
        book = types.SimpleNamespace(
            sheet_names=lambda: ["S"], sheet_by_name=lambda name: sheet, datemode=0, format_map=formats,
            xf_list=[types.SimpleNamespace(format_key=0), types.SimpleNamespace(format_key=5)],
            release_resources=lambda: None)
        with mock.patch.object(xlrd, "open_workbook", return_value=book):
            rows, gaps = self.read("x.xls", b"mock")
        self.assertEqual((rows, gaps), ([{"code": "A", "len": "12.5", "len (format)": '0.0" mm"',
                                          "len (comment)": "at 20 C"}], []))

        def refuse_formats(*_, formatting_info, **__):
            if formatting_info:
                raise NotImplementedError("formats")
            return book
        with mock.patch.object(xlrd, "open_workbook", side_effect=refuse_formats):
            rows, gaps = self.read("y.xls", b"mock without formats")
        self.assertEqual(rows, [{"code": "A", "len": "12.5", "len (comment)": "at 20 C"}])
        self.assertIn("a unit or a percent sign of a format is absent", gaps[0])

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
        self.assertIn("depth: int64", entry["table"][0]["header"])
        empty = next(line for line in self.rows() if line["locator"] == 'quarx.parquet {"row":3}')
        self.assertEqual(empty["columns"], [])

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
        self.assertIn("Title: Quarx classification 7 (date 2030-01-01, name QRX, version 7)", entry["notes"])
        self.assertIn("Meta lang: xx", entry["notes"])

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
        for key in ("rows", "rows_sha256", "table", "tools", "notes"):
            entry.pop(key)
        entry["class"] = "unsupported"
        extract.write_json(self.out / "manifest.json", manifest, 2)
        again = self.run_main(["quarx.csv"])
        self.assertEqual((again["extracted"], again["kept"]), (["t0"], []))
        self.assertEqual(again["files"][0]["class"], "structured")

    def test_earlier_docling_entry_of_a_table_source_gets_a_new_read_into_a_row_file(self):
        (self.src / "quarx.csv").write_text("code\nA\n", encoding="utf-8")
        self.run_main(["quarx.csv"])
        manifest = extract.read_manifest(self.out)
        entry = manifest["files"][0]
        document = self.out / "docling" / "t0.json"
        document.write_text('{"texts":[]}', encoding="utf-8")
        for key in ("rows", "rows_sha256", "notes"):
            entry.pop(key)
        entry.update({"class": "docling", "docling": "docling/t0.json",
                      "docling_sha256": extract.sha256_file(document)})
        extract.write_json(self.out / "manifest.json", manifest, 2)
        again = self.run_main(["quarx.csv"])
        self.assertEqual((again["extracted"], again["kept"]), (["t0"], []))
        entry = again["files"][0]
        self.assertEqual((entry["class"], entry["docling"], entry["rows"]), ("structured", None, "rows/t0.jsonl"))
        self.assertEqual([line["columns"] for line in self.rows()], [[["code", "A"]]])

    def test_rdf_entry_and_row_entry_split_the_structured_sources(self):
        import build
        (self.src / "quarx.csv").write_text("code\nA\n", encoding="utf-8")
        (self.src / "quarx.ttl").write_text("<http://example.org/a> <http://example.org/b> \"c\" .\n",
                                            encoding="utf-8")
        listing = write_list(self.tmp, [dict(id="t0", path="src/quarx.csv"), dict(id="t1", path="src/quarx.ttl")])
        manifest = extract.main(listing, self.out)
        entries = {entry["id"]: entry for entry in manifest["files"]}
        self.assertEqual([entries[key]["class"] for key in ("t0", "t1")], ["structured", "structured"])
        self.assertEqual((extract.rdf_entry(entries["t0"]), extract.row_entry(entries["t0"])), (False, True))
        self.assertEqual((extract.rdf_entry(entries["t1"]), extract.row_entry(entries["t1"])), (True, False))
        self.assertNotIn("rows", entries["t1"])
        # Step decision-review skips the structured sources: no text file of t0 and t1.
        self.assertEqual(build.review_texts(self.out, listing), {})

    def test_build_gives_the_row_file_reason_in_verify_extraction_and_the_import_reason_in_terms(self):
        # A .ttl entry needs the steps load and import before verify_extractions; the test of
        # extract.rdf_entry covers the RDF side of the class structured.
        import build
        import ontology
        (self.src / "quarx.csv").write_text("code\nA\n", encoding="utf-8")
        listing = write_list(self.tmp, [dict(id="t0", path="src/quarx.csv")])
        extract.main(listing, self.out)
        db = self.tmp / "kb.sqlite3"
        ontology.open_db(db, "init").close()
        result = build.verify_extractions(db, self.out, listing, on="2030-01-01")
        self.assertEqual(result["editions"], {})
        self.assertEqual([(line["edition_id"], line["class"], line["reason"]) for line in result["without_text"]],
                         [("ed:t0", "structured", build.ROW_FILE_REASON)])
        documents = build.term_documents(self.out, listing, db)
        self.assertEqual([(d["id"], d["text"], d["format"], d["map"], d["reason"]) for d in documents],
                         [("t0", None, None, None, build.IMPORT_REASON)])

    def test_moved_row_file_gives_a_new_read(self):
        (self.src / "quarx.csv").write_text("code\nA\n", encoding="utf-8")
        self.run_main(["quarx.csv"])
        (self.out / "rows" / "t0.jsonl").unlink()
        again = self.run_main(["quarx.csv"])
        self.assertEqual((again["extracted"], again["kept"]), (["t0"], []))
        self.assertEqual(len(self.rows()), 1)

    def test_row_file_holds_a_repeated_column_name(self):
        (self.src / "quarx.csv").write_text("code,code\nA,B\n", encoding="utf-8")
        self.run_main(["quarx.csv"])
        self.assertEqual(self.rows()[0]["columns"], [["code", "A"], ["code (column 2)", "B"]])

    def test_table_reader_imports_no_docling_module(self):
        import ast
        tree = ast.parse((ROOT / "kb" / "extract.py").read_text(encoding="utf-8"))
        names = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
        readers = ["table_rows", "database_rows", "write_row_file"] + [function.__name__ for function
                                                                       in extract.TABLE_READERS.values()]
        for name in readers:
            for node in ast.walk(names[name]):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    modules = [alias.name for alias in node.names] + [getattr(node, "module", None) or ""]
                    self.assertFalse(any("docling" in module for module in modules), name)
                elif isinstance(node, ast.Name):
                    self.assertNotIn("docling", node.id.lower(), name)

    def test_output_write_error_gets_the_reason_table_output_failed(self):
        (self.src / "quarx.csv").write_text("code\nA\n", encoding="utf-8")

        class Full:
            def write(self, text):
                raise OSError(28, "No space left on device")

        with mock.patch.object(extract, "_publish", lambda target, write: write(Full())):
            with self.assertRaisesRegex(OSError, "table output failed: .*No space left on device"):
                self.run_main(["quarx.csv"])

    def test_csv_row_number_counts_csv_records(self):
        (self.src / "m.csv").write_text('a,b\n1,"x\ny"\n2,z\n', encoding="utf-8")
        self.check("m.csv", [("m.csv", 2)], ['m.csv {"row":1}', 'm.csv {"row":2}'], 'm.csv {"row":2}',
                   ["a: 2", "b: z"])

    def test_json_list_of_objects_gives_one_table_named_after_the_file(self):
        data = [{"code": "A", "label": "Alpha", "tags": ["x", "y"], "info": {"active": True, "size": 3}},
                {"code": "B", "label": None, "info": {"note": "n"}}]
        (self.src / "items.json").write_text(json.dumps(data), encoding="utf-8")
        entry = self.check("items.json", [("items.json", 2)], ['items.json {"row":1}', 'items.json {"row":2}'],
                           'items.json {"row":1}',
                           ["code: A", "label: Alpha", 'tags: ["x", "y"]', "info.active: true", "info.size: 3"])
        self.assertIn("json", entry["tools"])
        self.assertEqual(entry["table"][0]["header"], ["columns: code, label, tags, info.active, info.size, info.note"])
        self.assertEqual(self.rows()[1]["columns"], [["code", "B"], ["info.note", "n"]])

    def test_json_object_gives_one_table_per_list_of_objects_named_after_the_key_path(self):
        data = {"version": 2, "meta": {"name": "quarx", "tags": ["a"]},
                "items": [{"code": "A"}, {"code": "B", "parts": [{"code": "B1"}]}],
                "groups": {"members": [{"id": "m1", "codes": [1, 2]}]}}
        (self.src / "doc.json").write_text(json.dumps(data), encoding="utf-8")
        entry = self.check("doc.json", [("meta.tags", 1), ("items", 2), ("groups.members", 1)],
                           ['items {"row":1}', 'items {"row":2}', 'groups.members {"row":1}'],
                           'groups.members {"row":1}', ["id: m1", "codes: [1, 2]"])
        self.assertEqual(entry["notes"], ["version: 2", "meta.name: quarx"])
        self.assertEqual(self.rows()[0]["columns"], [["value", "a"]])
        self.assertEqual(self.rows()[2]["columns"], [["code", "B"], ["parts", '[{"code": "B1"}]']])

    def test_json_list_of_scalars_in_an_object_gives_a_table_of_values(self):
        (self.src / "rules.json").write_text('{"kind": "rule", "values": [1, "x", true, null]}', encoding="utf-8")
        entry = self.check("rules.json", [("values", 3)],
                           ['values {"row":1}', 'values {"row":2}', 'values {"row":3}'], 'values {"row":3}',
                           ["value: true"])
        self.assertEqual(entry["table"][0]["header"], ["columns: value"])
        self.assertEqual(entry["notes"], ["kind: rule", "not read: item 4 of values (null)"])

    def test_json_mixed_list_gives_a_row_per_object_and_a_note_per_other_item(self):
        (self.src / "mixed.json").write_text('[{"a": 1}, 2, {"a": 3}]', encoding="utf-8")
        entry = self.check("mixed.json", [("mixed.json", 2)], ['mixed.json {"row":1}', 'mixed.json {"row":3}'],
                           'mixed.json {"row":3}', ["a: 3"])
        self.assertEqual(entry["notes"], ["not read: item 2 of mixed.json (number)"])

    def check_unsupported_json(self, text):
        """A .json file without a table gets class unsupported, class_reason "no list of objects", no row file and
        one line of the error document."""
        (self.src / "x.json").write_text(text, encoding="utf-8")
        entry = self.run_main(["x.json"])["files"][0]
        self.assertEqual((entry["class"], entry["class_reason"]), ("unsupported", extract.JSON_NO_TABLE))
        self.assertNotIn("rows", entry)
        self.assertFalse((self.out / "rows" / "t0.jsonl").exists())
        errors = [json.loads(line) for line in (self.out / "errors.jsonl").read_text().splitlines()]
        self.assertEqual([(line["step"], line["source"], line["record"], line["reason"]) for line in errors],
                         [("extract", "t0", None, "class unsupported: no list of objects")])

    def test_json_top_level_scalar_is_unsupported(self):
        self.check_unsupported_json("3")

    def test_json_null_is_unsupported(self):
        self.check_unsupported_json("null")

    def test_json_empty_list_is_unsupported(self):
        self.check_unsupported_json("[]")

    def test_json_empty_object_is_unsupported(self):
        self.check_unsupported_json("{}")

    def test_json_list_of_lists_is_unsupported(self):
        self.check_unsupported_json("[[1, 2], [3]]")

    def test_json_key_path_of_three_levels_names_the_table(self):
        (self.src / "deep.json").write_text('{"a": {"b": {"c": [{"k": {"m": {"n": "v"}}}]}}}', encoding="utf-8")
        self.check("deep.json", [("a.b.c", 1)], ['a.b.c {"row":1}'], 'a.b.c {"row":1}', ["k.m.n: v"])

    def test_json_dot_inside_a_key_gets_a_backslash(self):
        text = json.dumps({"a.b": [{"x\\y": 1, "p.q": 2, "p": {"q": 3}}], "a": {"b": [{"x": 4}]}})
        (self.src / "dots.json").write_text(text, encoding="utf-8")
        entry = self.check("dots.json", [("a\\.b", 1), ("a.b", 1)], ['a\\.b {"row":1}', 'a.b {"row":1}'],
                           'a\\.b {"row":1}', ["x\\\\y: 1", "p\\.q: 2", "p.q: 3"])
        self.assertEqual(entry["table"][0]["header"], ["columns: x\\\\y, p\\.q, p.q"])

    def test_json_repeated_key_keeps_the_last_value_and_gives_a_note(self):
        text = '{"z": 1, "z": 2, "rows": [{"a": 1, "a": 2, "n": {"q": 1, "q": 2}}, {"a": 3, "a": 4}]}'
        (self.src / "rep.json").write_text(text, encoding="utf-8")
        entry = self.check("rep.json", [("rows", 2)], ['rows {"row":1}', 'rows {"row":2}'], 'rows {"row":1}',
                           ["a: 2", "n.q: 2"])
        self.assertEqual(entry["notes"], ["repeated key z at rep.json", "z: 2", "repeated key a at rows",
                                          "repeated key q at rows.n"])

    def test_json_rows_come_from_a_generator(self):
        path = self.src / "items.json"
        path.write_text('[{"code": "A"}, {"code": "B"}]', encoding="utf-8")
        spec = extract._json_tables(path)
        self.assertIsInstance(spec["tables"][0]["rows_of"](), types.GeneratorType)
        self.assertIsInstance(extract._json_rows("t", [{"a": 1}], "object"), types.GeneratorType)

    def test_json_file_parses_once(self):
        (self.src / "items.json").write_text('[{"code": "A"}]', encoding="utf-8")
        with mock.patch.object(extract, "read_json_source", wraps=extract.read_json_source) as read:
            self.run_main(["items.json"])
        self.assertEqual(read.call_count, 1)

    def test_broken_json_goes_to_the_error_document(self):
        reason = self.check_broken("broken.json", b'{"items": [{"code": ')
        errors = [json.loads(line) for line in (self.out / "errors.jsonl").read_text().splitlines()]
        self.assertEqual([(line["step"], line["source"], line["record"], line["reason"]) for line in errors],
                         [("extract", "t0", None, reason)])

    def test_keep_rule_reads_no_kept_json_file(self):
        (self.src / "items.json").write_text('[{"code": "A"}]', encoding="utf-8")
        self.run_main(["items.json"])
        with mock.patch.object(extract, "read_json_source", wraps=extract.read_json_source) as read:
            again = self.run_main(["items.json"])
        self.assertEqual((again["extracted"], again["kept"], read.call_count), ([], ["t0"], 0))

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
        target = self.out / "rows" / "t0.jsonl"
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
        self.assertEqual(manifest["files"][0]["table"], [{"table": "quarx.csv", "rows": 3, "read": 3,
                                                          "header": ["columns: code", 'separator: ","'],
                                                          "columns": ["code"]}])

    def test_keep_rule_reads_again_a_table_entry_with_fewer_rows_read_than_rows(self):
        (self.src / "quarx.tsv").write_text("code\nA\nB\n", encoding="utf-8")
        self.run_main(["quarx.tsv"])
        manifest = extract.read_manifest(self.out)
        manifest["files"][0]["table"][0]["read"] = 1
        extract.write_json(self.out / "manifest.json", manifest, 2)
        again = self.run_main(["quarx.tsv"])
        self.assertEqual((again["extracted"], again["kept"]), (["t0"], []))
        self.assertEqual(again["files"][0]["table"], [{"table": "quarx.tsv", "rows": 2, "read": 2,
                                                       "header": ["columns: code", 'separator: "\\t"'],
                                                       "columns": ["code"]}])

    def test_entry_class_of_a_table_suffix_reads_no_file(self):
        for name in ("a.csv", "b.TSV", "c.xlsx", "d.xls", "e.parquet", "f.tabs", "g.xml", "h.json"):
            self.assertEqual(extract.entry_class(self.tmp / "missing" / name), "structured")


if __name__ == "__main__":
    unittest.main()
