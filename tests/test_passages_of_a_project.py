"""Recall of project documents and functions by a question in other words, over invented projects."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from harness import operations, passages
from harness.state import PassageMatch, Store
from test_functional_recall import RecallProject


class PassageProject(RecallProject):
    def setUp(self):
        super().setUp()
        self.cache = self.root / "cache"
        change = patch.dict(os.environ, XDG_CACHE_HOME=str(self.cache), XDG_CONFIG_HOME=str(self.root / "config"))
        change.start()
        self.addCleanup(change.stop)

    def put(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def git(self, *arguments):
        subprocess.run(["git", "-C", str(self.project), *arguments], check=True, capture_output=True)

    def ask(self, text, *options, source="documents", **expected):
        return self.cli("recall", text, "--source", source, *options, **expected)

    def ids(self, text, *options, **expected):
        return [row["reference"]["id"] for row in self.ask(text, *options, **expected)["references"]]

    def state(self, page, name):
        return next(row for row in page["sources"] if row["source"] == name)

    def words(self, text):
        """Return the reply without the count and the time of the files, which change with the stored words."""
        page = self.ask(text)
        self.state(page, "documents").pop("reading")
        return page

    def pages(self, command):
        rows = []
        while command:
            page = self.cli(*shlex.split(command)[1:])
            self.assertEqual(page["offset"], len(rows))
            rows += page["references"]
            command = page["next"]
        self.assertEqual(len(rows), page["total"])
        self.assertEqual(len({json.dumps(row["reference"]) for row in rows}), len(rows))
        return rows


class DocumentTests(PassageProject):
    GUIDE = (
        "# Greenhouse guide\n\n## Watering\n\nOpen the drip line before sunrise.\nClose the line when the soil sensor\nreads above 40 %.\n\n"
        "- Clean the inlet filter each Monday.\n- Replace a cracked emitter.\n\n"
        "| Crop | Night temperature |\n| --- | --- |\n| Tomato | 16 degrees |\n| Basil | 18 degrees |\n\n"
        "## Payroll\n\nThe clerk exports the payroll ledger on the last working day.\n\n```sh\nledger export --month\n```\n")

    def test_a_question_in_other_words_finds_its_passage(self):
        self.put("docs/guide.md", self.GUIDE)
        for question, ident, locator, finding in (
                ("When must I close the drip line?", "docs/guide.md#L5", "L5-L7",
                 "Open the drip line before sunrise.\nClose the line when the soil sensor\nreads above 40 %."),
                ("How often does somebody clean the filters?", "docs/guide.md#L9", "L9", "- Clean the inlet filter each Monday."),
                ("Which temperature does a tomato need?", "docs/guide.md#L14", "L14", "| Tomato | 16 degrees |"),
                ("Who exports the ledger of the payroll?", "docs/guide.md#L19", "L19",
                 "The clerk exports the payroll ledger on the last working day.")):
            with self.subTest(question=question):
                page = self.ask(question)
                row = page["references"][0]
                self.assertEqual((row["reference"]["id"], row["locator"], row["finding"]), (ident, locator, finding))
                self.assertEqual((row["eligibility"], row["authority"]), ("UNKNOWN", "NONE"))
                self.assertEqual(set(row["reference"]), {"kind", "id", "revision", "digest"})
                self.assertTrue(row["match"]["reason"].startswith("the passage holds "))
                self.assertNotIn("hit", row)

    def test_an_absent_object_and_a_number_alone_give_no_match(self):
        self.put("docs/guide.md", self.GUIDE)
        for question in ("Why does the crane rust?", "Is 40 the answer?", "Compare the elevators.", "what is it?"):
            with self.subTest(question=question):
                page = self.ask(question)
                self.assertEqual((page["status"], page["total"], page["next"]), ("EMPTY", 0, None))
        self.assertEqual(self.state(self.ask("Clean the crane filter"), "documents")["absent_words"], ["crane"])
        self.assertEqual(self.state(self.ask("Clean the filter"), "documents")["absent_words"], [])
        page = self.ask("Clean the inlet filtre")
        self.assertIn("similar spelling only: filtre (filter)", page["references"][0]["match"]["reason"])

    def test_a_word_that_no_file_holds_removes_no_passage(self):
        self.put("docs/crane.md", "# Lifting\n\nThe crane hook carries 20 kN at most.\n")
        self.put("docs/press.md", "# Press\n\nNever open the guard of the press.\n")
        self.put("docs/drawing.md", "# Drawings\n\n| Drawing | Sheet |\n| --- | --- |\n| Housing | 4 |\n")
        cases = (("What is the maximum weight for the crane hook?", "docs/crane.md#L3", ["maximum", "weight"]),
                 ("Can an apprentice obtain clearance beyond the guard?", "docs/press.md#L3", ["apprentice", "obtain", "clearance", "beyond"]),
                 ("Which folio illustrates the housing?", "docs/drawing.md#L5", ["folio", "illustrates"]))
        for count in (0, 3, 30):
            for number in range(count):
                self.put(f"notes/n{number}.md", f"# Note {number}\n\nThe canteen serves soup on day {number}.\n")
            for question, ident, absent in cases:
                with self.subTest(question=question, files=count):
                    page = self.ask(question)
                    self.assertEqual((page["references"][0]["reference"]["id"], self.state(page, "documents")["absent_words"]),
                                     (ident, absent))
        self.put("tools/lift.py", "def hook_load():\n    '''Return the load of the crane hook.'''\n")
        self.assertEqual(self.ids("estimate the maximum tonnage of a crane hook", source="helpers"), ["tools/lift.py#L1"])

    def test_two_common_words_below_one_third_of_the_weight_come_after_the_others(self):
        for number in range(30):
            self.put(f"log/n{number}.md", f"The pump and the valve run in shift {number}.\n")
        self.put("docs/seal.md", "The pump and the valve need a graphite gasket with a copper ring.\n")
        question = "graphite gasket with a copper ring for the pump and the valve"
        page = self.ask(question, "--limit", "all")
        first, *rest = page["references"]
        self.assertEqual((first["reference"]["id"], first["match"]["reason"].count(passages.FEW_WORDS)), ("docs/seal.md#L1", 0))
        self.assertEqual((page["total"], len(rest), self.state(page, "documents")["few_words"]), (31, 30, 30))
        self.assertTrue(all(row["match"]["reason"].endswith(passages.FEW_WORDS) for row in rest))
        page = self.ask("the pump and the valve", "--limit", "all")
        self.assertEqual((page["total"], self.state(page, "documents").get("few_words")), (31, None))

    def test_one_common_word_of_a_request_still_gives_its_passage(self):
        self.put("docs/rules.md", "# Rules\n\nNever use sudo on this computer.\n")
        for number in range(30):
            self.put(f"notes/n{number}.md", f"# Note {number}\n\nThe assistant can obtain privileges on day {number}.\n")
        page = self.ask("Can the assistant obtain superuser privileges via sudo?", "--limit", "all")
        self.assertIn("docs/rules.md#L3", [row["reference"]["id"] for row in page["references"]])

    def test_a_named_file_stands_before_a_shorter_passage_of_another_file(self):
        self.put("docs/two.md", "The rotor needs balance.\n")
        self.put("docs/one.md", "The rotor needs balance after each repair of the shaft, the bearing, the coupling, the fan, the housing and the "
                                "cover, and the crew writes the result of the balance into the log of the machine room.\n")
        self.assertEqual(self.ids("rotor balance"), ["docs/two.md#L1", "docs/one.md#L1"])
        self.assertEqual(self.ids("rotor balance in docs/one.md"), ["docs/one.md#L1", "docs/two.md#L1"])

    def test_a_common_word_of_a_heading_is_no_name(self):
        for number in range(1, 6):
            self.put(f"cards/JR-{number}.md", f"# Document JR-{number}\n\nWrench setting {number}.\n")
        self.put("docs/style.md", "# Style\n\nKeep the documents of the project short and write the total first.\n")
        self.assertEqual(self.ids("Put the total of the project documents first")[0], "docs/style.md#L3")

    def test_an_identifier_gives_its_lines_and_no_other_number(self):
        self.put("docs/mixer.md", "# Mixer M-20\n\nThe mixer M20 runs at 90 rpm.\nThe mixer M-21 is new.\n\n"
                                  "The mixer M-21 has a loud bearing.\n\nA loud bearing of a mixer needs grease.\n")
        page = self.ask("Why is the bearing of mixer M-20 loud?")
        self.assertEqual([row["reference"]["id"].partition("#")[2] for row in page["references"]], ["L1", "L3", "L8"])
        self.assertNotIn("M-21", json.dumps(page["references"]))
        self.put("docs/bays.md", "Measure the bays 1 to 5 today.\n")
        page = self.ask("Measure bay 3 and rack 9")
        self.assertEqual(([row["reference"]["id"] for row in page["references"]], self.state(page, "documents")["absent_words"]),
                         (["docs/bays.md#L1"], ["rack", "9"]))
        self.put("docs/bays.md", "Bay 5 is empty.\n\nBay 9 is full.\n\nBay 04 is wet.\n")
        self.assertEqual(self.ids("Measure the bays 4 to 6"), ["docs/bays.md#L1", "docs/bays.md#L5"])

    def test_a_similar_spelling_stands_after_the_exact_name(self):
        self.put("docs/a.md", "The mixr M-20 stops.\n")
        self.put("docs/b.md", "The mixer M-20 starts.\n")
        page = self.ask("mixer 20")
        self.assertEqual([row["reference"]["id"] for row in page["references"]], ["docs/b.md#L1", "docs/a.md#L1"])
        self.assertEqual(self.ids("mixer M-20"), ["docs/b.md#L1", "docs/a.md#L1"])

    def test_a_long_passage_gives_the_part_with_the_answer(self):
        filler = "The yard has a gate and a fence. " * 40
        self.put("docs/yard.md", filler + "The night guard keeps the spare key in the blue cabinet. " + filler + "\n")
        row = self.ask("Where is the spare key of the guard?")["references"][0]
        text = (self.project / "docs/yard.md").read_text().rstrip("\n")
        self.assertIn("spare key in the blue cabinet", row["finding"])
        self.assertIn(row["finding"], text)
        self.assertEqual((len(row["finding"]), row["finding_characters"]), (passages.EXCERPT, len(text)))
        for size in (passages.EXCERPT, passages.EXCERPT + 1):
            line = ("spare key " * 100)[:size - 1] + "."
            self.put("docs/yard.md", line + "\n")
            row = self.ask("spare key")["references"][0]
            self.assertEqual((len(row["finding"]), row.get("finding_characters")), (600, None if size == 600 else 601))

    def test_test_data_stands_after_the_project_documents(self):
        line = "The valve torque limit has a tolerance.\n"
        self.put("tests/data/valve.md", line * 2)
        self.put("tests/linked.md", line)
        self.put("tests/data/far.md", line)
        self.put("bench tests/records.md", line)
        self.put("tests/check.py", "pass\n")
        self.put("zone/valve.md", "Text on the tolerance of a valve and on many other parts of the plant, with a torque.\n")
        self.put("docs/index.md", "See [the check](../tests/linked.md#top).\n")
        page = self.ask("valve torque tolerance")
        rows = {row["reference"]["id"].partition("#")[0]: row for row in page["references"]}
        self.assertEqual(sorted(list(rows)[-2:]), ["tests/data/far.md", "tests/data/valve.md"])
        self.assertEqual({name for name, row in rows.items() if row.get("origin") == "test data"},
                         {"tests/data/far.md", "tests/data/valve.md"})
        self.assertIn("tests", rows["tests/data/far.md"]["reason"])
        self.assertEqual(page["total"], 5)
        self.put("tests/data/valve.md", "The valve V-77 leaks.\n")
        self.assertEqual(self.ids("valve V-77")[0], "tests/data/valve.md#L1")

    def test_exclusions_name_the_object_of_the_request(self):
        self.put("docs/rules.md", "Do not paint the pump P-7. The pump P-7 is blue.\n\nDo not paint the walls of the pump room.\n")
        items = self.ask("Paint the pump P-7")["context"]["exclusions"]["items"]
        self.assertEqual([(row["text"], row["locator"]) for row in items if row["origin"] == "document"],
                         [("Do not paint the pump P-7.", "docs/rules.md#L1")])
        page = self.ask("Paint the walls of the pump room")
        self.assertEqual((page["total"] > 0, page["context"]["exclusions"]["items"]), (True, []))
        state = self.store.empty()
        state["jobs"]["one"] = self.job("one", scope={"object": "pump room"})
        self.write(state)
        items = self.ask("Paint the walls of the pump room")["context"]["exclusions"]["items"]
        self.assertEqual([row["text"] for row in items], ["Do not paint the walls of the pump room."])

    def test_a_page_gives_the_best_of_each_source_and_the_way_to_the_rest(self):
        for number in range(95):
            self.put(f"docs/n{number:02}.md", f"The kiln burner needs a new nozzle, note {number}.\n")
        self.put("tools/kiln.py", "".join(f"def nozzle_{number}():\n    '''Change the nozzle of the kiln burner.'''\n" for number in range(50)))
        question, both = "kiln burner nozzle", ("--source", "helpers")
        page = self.ask(question, *both)
        self.assertEqual([self.state(page, name)["shown"] for name in ("documents", "helpers")], [40, 40])
        self.assertEqual([self.state(page, name)["total"] for name in ("documents", "helpers")], [95, 50])
        self.assertEqual((page["total"], len(page["references"])), (145, 80))
        rows = self.pages(shlex.join(["eng_sk", "recall", question, "--source", "documents", *both]))
        for limit in ("all", "145", "200"):
            whole = self.ask(question, *both, "--limit", limit)
            self.assertEqual((whole["references"], whole["next"]), (rows, None))
        few = self.ask(question, *both, "--limit", "3")
        self.assertEqual(few["references"], rows[:3])
        self.assertIn("--limit 3", few["next"])
        self.assertEqual(self.cli(*shlex.split(few["next"])[1:])["references"], rows[3:6])


class WordStatementTests(PassageProject):
    """The reply states what the matches hold of the request: its main words, the absent words and the words near them."""

    TOOLS = (
        "def rotate(shape):\n    '''Rotate a shape by an angle around its centre.'''\n    return shape\n\n\n"
        "def mirror(shape):\n    '''Mirror a shape at a line.'''\n    return shape\n\n\n"
        "def calibrate(sensor):\n    '''Calibrate a humidity sensor against two reference salts.'''\n    return sensor\n\n\n"
        "def salts():\n    '''Read the table of the reference salts.'''\n    return []\n\n\n"
        "def line_width(line):\n    '''Give the width of a line of the drawing.'''\n    return line\n")

    def words(self, text, *options, source="helpers"):
        page = self.ask(text, *options, source=source)
        return page, self.state(page, source)

    def test_the_reply_names_the_main_words_that_no_match_holds_together(self):
        self.put("tools/draw.py", self.TOOLS)
        self.put("docs/a.md", "The compressor starts at noon.\n\nThe warranty of the ladder ends in May.\n\nThe filter is blue.\n")
        for source, text, words in (
                ("helpers", "mirror a humidity table", {"mirror", "humidity"}),
                ("helpers", "rotate the humidity sensor", {"rotate", "humidity"}),
                ("documents", "What is the warranty of the compressor?", {"warranty", "compressor"}),
                ("helpers", "calibrate a barometer", {"calibrate", "barometer"})):
            with self.subTest(text=text):
                page, row = self.words(text, source=source)
                main = row["main_words"]
                self.assertLessEqual(words, set(main["words"]))
                self.assertEqual((main["together"], main["fewer"]), (0, page["total"]))
                self.assertGreater(page["total"], 0)
                self.assertTrue(main["note"].startswith("no match holds these words together"), main["note"])

    def test_a_present_function_holds_the_main_words_together(self):
        self.put("tools/draw.py", self.TOOLS)
        for text, ident in (("calibrate the humidity sensor", "tools/draw.py#L11"), ("rotate a shape by an angle", "tools/draw.py#L1"),
                            ("read the table of the salts", "tools/draw.py#L16")):
            with self.subTest(text=text):
                page, row = self.words(text)
                main = row["main_words"]
                self.assertEqual(page["references"][0]["reference"]["id"], ident)
                self.assertGreaterEqual(main["together"], 1)
                self.assertEqual(main["together"] + main["fewer"], page["total"])
                self.assertNotIn("note", main)

    def test_one_subject_word_gives_no_main_words_and_a_similar_spelling_holds_none(self):
        self.put("tools/draw.py", self.TOOLS)
        for text in ("mirror", "search the function that uses a mirror"):
            row = self.words(text)[1]
            self.assertNotIn("main_words", row, text)
        page, row = self.words("mirorr a shape")
        self.assertIn("similar spelling only: mirorr (mirror)", page["references"][0]["match"]["reason"])
        self.assertEqual((row["main_words"]["words"], row["main_words"]["together"]), (["mirorr", "shape"], 0))

    def test_each_weaker_match_stays_reachable(self):
        for number in range(130):
            self.put(f"log/n{number}.md", f"The crew reads the pressure in shift {number}.\n")
        self.put("docs/turbine.md", "The turbine needs a new blade.\n")
        text = "pressure of the turbine"
        page, row = self.words(text, "--limit", "50", source="documents")
        self.assertEqual((page["total"], row["main_words"]["together"], row["main_words"]["fewer"], row["few_words"]), (131, 0, 131, 130))
        self.assertEqual(len(self.pages(shlex.join(["eng_sk", "recall", text, "--source", "documents", "--limit", "50"]))), 131)

    def test_an_absent_word_gets_the_near_words_of_the_files(self):
        self.put("tools/draw.py", self.TOOLS + "\n\ndef calibration_date():\n    '''Date of the last calibration.'''\n")
        page, row = self.words("calibrator for a glockenspiel sensor")
        self.assertEqual(row["absent_words"], ["calibrator", "glockenspiel"])
        self.assertEqual(row["near_words"], dict(calibrator=dict(words=["calibrate", "calibration"], total=2),
                                                 glockenspiel=dict(words=[], total=0)))
        self.assertNotIn("near_words", self.words("humidity sensor")[1])
        self.assertEqual(self.words("sensor 48213")[1]["near_words"], {"48213": dict(words=[], total=0)})
        self.put("docs/a.md", "The insulated wall is dry.\n")
        self.assertEqual(self.words("insulator of the wall", source="documents")[1]["near_words"],
                         dict(insulator=dict(words=["insulated"], total=1)))

    def test_a_long_list_of_near_words_gives_its_total_and_the_command_for_each_one(self):
        count = operations.NEAR_WORDS + 5
        names = [f"transform{chr(97 + number // 26)}{chr(97 + number % 26)}" for number in range(count)]
        self.put("docs/a.md", "The cabinet is grey.\n\n" + " ".join(names) + "\n")
        near = self.words("cabinet transformator", source="documents")[1]["near_words"]["transformator"]
        self.assertEqual((len(near["words"]), near["total"]), (operations.NEAR_WORDS, count))
        page = self.cli(*shlex.split(near["more"])[1:])
        near = self.state(page, "documents")["near_words"]["transformator"]
        self.assertEqual((sorted(near["words"]), near["total"], "more" in near), (names, count, False))


class AddressTests(PassageProject):
    def test_an_address_is_one_word(self):
        self.put("tools/net.py", "def split(text):\n    '''Give part 0 and part 1 of a text of 127 letters to a relay.'''\n\n\n"
                                 "def listen(port):\n    '''Open the relay on 127.0.0.1 and wait.'''\n")
        self.put("docs/net.md", "The hall has 10 doors, 0 windows and 7 lamps.\n\nThe printer answers at 10.0.0.7:9100.\n\n"
                                "The scanner answers at 10.0.0.70.\n\nThe subnet is 10.0.0.7/24.\n")
        page = self.ask("a relay on 127.0.0.1", source="helpers")
        self.assertEqual(page["references"][0]["reference"]["id"], "tools/net.py#L5")
        self.assertEqual([row["match"]["reason"].split(";")[0] for row in page["references"]],
                         ["the passage holds relay, 127.0.0.1", "the passage holds relay"])
        self.assertEqual(sorted(self.ids("10.0.0.7")), ["docs/net.md#L3", "docs/net.md#L7"])
        self.assertEqual(self.ids("What is at 10.0.0.70?"), ["docs/net.md#L5"])
        self.assertEqual(self.state(self.ask("printer at 10.0.0.8"), "documents")["absent_words"], ["10.0.0.8"])

    def test_an_address_beside_its_name_and_a_port(self):
        self.put("docs/net.md", "The server 10.0.0.7:8080 is new.\n\nThe server 10.0.0.9 is old.\n\nThe server 10.0.0.7 has two fans.\n")
        self.assertEqual(sorted(self.ids("Restart server 10.0.0.7")), ["docs/net.md#L1", "docs/net.md#L5"])
        self.assertEqual(self.ids("Restart server 10.0.0.9"), ["docs/net.md#L3"])
        self.assertNotIn("docs/net.md#L1", self.ids("Restart server 10.0.0.7:443"))

    def test_an_address_beside_a_letter_is_one_word(self):
        self.put("docs/a.md", "该程序在10.20.30.41上启动模拟服务。\n\nFirmware v1.2.3.4 needs a restart.\n\n"
                              "サーバーは10.20.30.42です。\n\nCabinets 10, 20, 30 and 41 stand in the hall.\n")
        for request, address, line in (("模拟服务 10.20.30.41", "10.20.30.41", "docs/a.md#L1"), ("firmware 1.2.3.4 restart", "1.2.3.4", "docs/a.md#L3"),
                                       ("サーバー 10.20.30.42", "10.20.30.42", "docs/a.md#L5"), ("firmware v1.2.3.4", "1.2.3.4", "docs/a.md#L3")):
            with self.subTest(request=request):
                page = self.ask(request)
                row = self.state(page, "documents")
                self.assertEqual(page["references"][0]["reference"]["id"], line)
                self.assertNotIn(address, row.get("absent_words", []))
                self.assertNotEqual(row.get("main_words", {}).get("together"), 0)
        self.assertEqual(self.state(self.ask("cabinet 10.20.30.4"), "documents")["absent_words"], ["10.20.30.4"])

    def test_a_single_digit_without_a_name_gives_no_weight(self):
        self.put("docs/a.md", "Tray 3 has 2 screws, 5 nuts, 6 pins and 8 clips for the hatch.\n")
        self.put("docs/b.md", "The hatch of the vessel opens to the outside of the hall and carries a red lamp with a long cable.\n")
        self.assertEqual(self.ids("the hatch of the vessel, after 2 or 5 or 6 or 8")[0], "docs/b.md#L1")
        self.assertEqual(self.ids("tray 3"), ["docs/a.md#L1"])

    def test_a_cache_of_an_earlier_version_is_read_again(self):
        self.put("docs/net.md", "The relay answers at 192.168.4.20.\n")
        first = self.words("192.168.4.20")
        self.assertEqual(first["total"], 1)
        [stored] = (self.cache / "engineering-skills/recall").glob("*-documents.json")
        body = json.dumps(json.loads(stored.read_bytes())["files"], separators=(",", ":")).replace(
            '"192.168.4.20":1', '"192":1,"168":1,"4":1,"20":1').encode()
        head = f'{{"version":2,"project":"{self.store.key}","sha256":"{passages.digest(body)}","files":'
        stored.write_bytes(head.encode() + body + b"}")
        self.assertEqual(self.words("192.168.4.20"), first)


class FunctionTests(PassageProject):
    CODE = ('import os\n\n\ndef read_meter(path):\n    """Return the counter value of one energy meter. It opens the file."""\n    return 1\n\n\n'
            'class ParcelQueue:\n    """Order the parcels of a depot by their weight."""\n\n    @property\n    def heaviest(self):\n'
            '        """Give the parcel with the greatest mass."""\n        return None\n\n\n'
            'if os:\n    def convertUnits(value,\n                     unit="kg"):\n        # pounds to kilograms\n        return value\n')

    def test_a_description_finds_a_function_a_method_and_a_class(self):
        self.put("depot/tools.py", self.CODE)
        for question, line, locator, label, finding in (
                ("the function that reads the value of an energy meter", 4, "L4-L6", "read_meter",
                 "def read_meter(path): Return the counter value of one energy meter."),
                ("find the parcel with the greatest mass", 13, "L13-L15", "heaviest",
                 "def heaviest(self): Give the parcel with the greatest mass."),
                ("order parcels of the depot by weight", 9, "L9-L15", "ParcelQueue",
                 "class ParcelQueue: Order the parcels of a depot by their weight."),
                ("convert units", 19, "L19-L22", "convertUnits", 'def convertUnits(value, unit="kg"):')):
            with self.subTest(question=question):
                row = self.ask(question, source="helpers")["references"][0]
                self.assertEqual((row["reference"]["id"], row["locator"], row["labels"], row["finding"]),
                                 (f"depot/tools.py#L{line}", locator, [label], finding))
        self.assertEqual(self.ids("ParcelQueue", source="helpers")[0], "depot/tools.py#L9")
        page = self.ask("the function that paints a bridge", source="helpers")
        self.assertEqual((page["status"], self.state(page, "helpers")["absent_words"]), ("EMPTY", ["function", "paints", "bridge"]))

    def test_the_named_file_a_script_and_an_unreadable_file(self):
        for name in ("a/one.py", "b/two.py"):  # Equal code would appear one time.
            self.put(name, f"def load_table():\n    '''Load the table of tariffs.'''\n    return {name!r}\n")
        self.assertEqual(self.ids("load the table of tariffs in b/two.py", source="helpers")[0], "b/two.py#L1")
        self.put("scripts/mixer_m21.py", "def mixer_m21_speed(): return 1\n")
        self.put("scripts/mixer_m20.py", "def mixer_m20_speed(): return 1\n")
        self.assertEqual(self.ids("speed of mixer M-20", source="helpers"), ["scripts/mixer_m20.py", "scripts/mixer_m20.py#L1"])
        self.put("b/broken.py", "def (")
        page = self.ask("load the table of tariffs", source="helpers")
        self.assertEqual((page["total"], self.state(page, "helpers")["outcome"]), (2, "incomplete"))
        self.assertIn("b/broken.py (not a readable Python file)", self.state(page, "helpers")["reason"])

    def test_a_request_for_the_writers_of_a_database_gives_each_function_that_opens_one_to_write(self):
        self.put("depot/tools.py", (
            "import sqlite3\nfrom store import open_writer\n\n\n"
            "def direct(path):\n    return sqlite3.connect(f'file:{path}?mode=rw', uri=True)\n\n\n"
            'def through(path):\n    """Add the times. Each row gets one."""\n    with open_writer(path) as db:\n        db.execute("BEGIN")\n\n\n'
            "def reads(path):\n    return sqlite3.connect(f'file:{path}?mode=ro', uri=True)\n\n\n"
            "def memory():\n    return sqlite3.connect(':memory:')\n\n\n"
            "def outer(path):\n    def inner():\n        return sqlite3.connect(path)\n    return inner\n"))
        self.put("depot/names.py", 'def base_name(path):\n    """Return the name of the writer of a knowledge base file."""\n')
        self.put("tests/test_depot.py", "import sqlite3\n\n\ndef test_writer():\n    sqlite3.connect('base')\n")
        rows = self.ask("each writer of a knowledge base file", source="helpers")["references"]
        self.assertEqual({row["labels"][0] for row in rows[:3]}, {"direct", "through", "inner"})
        self.assertEqual(rows[3]["labels"], ["base_name"])
        self.assertIn("def through(path): Add the times. Writer: it opens a database file to write it, or states no read-only mode.",
                      [row["finding"] for row in rows])
        self.assertFalse([row for row in rows if row["labels"][0] in ("reads", "memory", "outer") and "Writer:" in row["finding"]])
        for text in ("which function writes a knowledge base file", "write the name of a knowledge base file"):
            with self.subTest(text):
                rows = self.ask(text, source="helpers")["references"]
                self.assertEqual({row["labels"][0] for row in rows[:3]}, {"direct", "through", "inner"})
        # Another request keeps the order of its words.
        self.assertEqual(self.ids("the name of a knowledge base file", source="helpers")[0], "depot/names.py#L1")

    def test_an_installed_library_is_no_project_file(self):
        for name in ("env/lib/x.py", "lib/site-packages/y.py", ".hidden/z.py", "own/w.py"):
            self.put(name, f"def weld_seam():\n    '''Weld the seam.'''\n    return {name!r}\n")
        self.put("env/pyvenv.cfg", "home = x\n")
        self.assertEqual(self.ids("weld the seam", source="helpers"), ["own/w.py#L1"])
        self.git("init", "-q")
        self.put(".gitignore", "env/\nlib/\n")
        self.assertEqual(sorted(self.ids("weld the seam", source="helpers")), [".hidden/z.py#L1", "own/w.py#L1"])


class LanguageTests(PassageProject):
    TYPED = """import { readFileSync } from "node:fs"; // The reader of the kiln file.

/** Return the binding file of a kiln. A kiln without one gives null. */
export function findBinding(folder: string): string | null {
  return folder;
}

// Weigh the parcels of a depot.
export const weighParcels = async (rows: number[]) => rows.length;

/**
 * Order the tariffs of a harbour.
 * @param rows each tariff
 */
export abstract class TariffTable<T> {
  /* Give the greatest tariff. */
  @cached
  greatest(): T | null { return null; }
  /** Paint the quay. */
  paint = () => { return 1; };
}

export default function () { return 2; }
"""

    def test_a_description_finds_a_typescript_function(self):
        self.put("src/kiln.ts", self.TYPED)
        for question, first, lines, label, finding in (
                ("find the binding file of a kiln", 4, "L4-L6", "findBinding",
                 "export function findBinding(folder: string): string | null Return the binding file of a kiln."),
                ("weigh the parcels of a depot", 9, "L9", "weighParcels",
                 "export const weighParcels = async (rows: number[]) => Weigh the parcels of a depot."),
                ("order the tariffs of a harbour", 15, "L15-L21", "TariffTable",
                 "export abstract class TariffTable<T> Order the tariffs of a harbour."),
                ("give the greatest tariff", 18, "L18", "greatest", "greatest(): T | null Give the greatest tariff."),
                ("paint the quay", 20, "L20", "paint", "paint = () => Paint the quay.")):
            with self.subTest(question=question):
                page = self.ask(question, source="helpers")
                row = page["references"][0]
                self.assertEqual((row["reference"]["id"], row["locator"], row["labels"], row["finding"]),
                                 (f"src/kiln.ts#L{first}", lines, [label], finding))
                self.assertEqual((self.state(page, "helpers")["outcome"], self.state(page, "helpers")["languages"]),
                                 ("complete_with_results", ["TypeScript"]))

    def test_each_form_of_a_javascript_function(self):
        self.put("web/view.jsx", "const Lamp = function () { return <b>x</b>; };\nmodule.exports.dimLamp = () => 1;\n"
                 "const table = { cleanLens() { return 1; }, 'polish-lens': () => 2 };\nclass Mast { #hoistFlag() {} }\n"
                 "function* countSails() {}\nlist.map(() => 3);\nexport default () => 4;\n")
        self.put("web/old.cjs", "\ufeffvar trimSail = function () {};\r\nlet plain = 4;\r\n")
        index = passages.Passages(self.store, "helpers")
        self.assertEqual({name: [(row[0], row[4]) for row in entry["passages"]] for name, entry in index.files.items()}, {
            "web/view.jsx": [(1, "Lamp"), (2, "dimLamp"), (3, "cleanLens"), (3, "polish-lens"), (4, "Mast"), (4, "hoistFlag"),
                             (5, "countSails"), (7, "default")],
            "web/old.cjs": [(1, "trimSail")]})
        self.assertEqual((index.unread, index.languages), ([], ["JavaScript"]))

    def test_the_functions_of_one_line_have_their_own_words_and_ids(self):
        self.put("dist/app.js", "/* \u00e9 */ function sealValve(a){return a} function readGauge(b){return b};var c=1,turnShaft=function(d){return d},"
                 "liftBeam=(e)=>e;const f={paintHull(){return 1}}\nfunction washDeck(){}\n")
        for question, ident in (("seal valve", "dist/app.js#L1"), ("read gauge", "dist/app.js#L1C41"), ("turn shaft", "dist/app.js#L1C81"),
                                ("wash deck", "dist/app.js#L2")):
            with self.subTest(question=question):
                self.assertEqual(self.ids(question, source="helpers"), [ident])
        [row] = self.ask("lift beam", source="helpers")["references"]
        self.assertEqual((row["labels"], row["finding"]), (["liftBeam"], "liftBeam=(e)=>"))

    def test_a_file_with_one_long_line_needs_linear_storage(self):
        def size(count):
            source = "".join(f"function f{number}(a,b){{var c=a+b*{number};return c.value(d{number})}};" for number in range(count))
            rows, _, _ = passages.script_passages("v.min.js", source + "var z=0" + "".join(f",g{number}=function(a){{return a}}" for number in range(count)))
            self.assertEqual((len(rows), len({(row[0], row[7]) for row in rows})), (2 * count, 2 * count))
            return len(json.dumps(rows))
        self.assertLess(size(400), 5 * size(100))

    def test_the_reply_names_each_program_without_a_reader(self):
        self.put("own/w.py", "def weld_seam():\n    '''Weld the seam.'''\n")
        self.put("cmd/main.go", "func weldSeam() {}\n")
        for number in range(101):
            self.put(f"lib/f{number:03}.lua", "function weld_seam() end\n")
        page = self.ask("weld the seam", source="helpers")
        row = self.state(page, "helpers")
        self.assertEqual((page["total"], row["outcome"], row["languages"]), (1, "incomplete", ["Python"]))
        self.assertIn("1 .go file (no reader for this language is installed): cmd/main.go; 101 .lua files", row["reason"])
        self.assertIn("lib/f099.lua and 1 more; find . -iname '*.lua' names each one", row["reason"])
        self.assertNotIn("lib/f100.lua", row["reason"])
        self.assertNotIn("reason", self.state(self.ask("weld the seam"), "documents"))

    def test_an_absent_reader_leaves_the_python_functions(self):
        self.put("own/w.py", "def weld_seam():\n    '''Weld the seam.'''\n")
        self.put("own/w.ts", "export function weldSeam() {}\n")
        with patch.dict(sys.modules, tree_sitter_typescript=None):
            index = passages.Passages(self.store, "helpers")
        self.assertEqual((list(index.files), index.unread),
                         (["own/w.py"], ["1 .ts file (no reader for this language is installed): own/w.ts"]))
        self.assertEqual(sorted(self.ids("weld the seam", source="helpers")), ["own/w.py#L1", "own/w.ts#L1"])

    def test_a_syntax_error_and_another_encoding(self):
        self.put("own/half.ts", "export function weldSeam() { return 1; }\nfunction ( {\n")
        self.put("own/latin.js", b"function weldSeam() { return '\xe9'; }\n")
        for _ in range(2):
            page = self.ask("weld seam", source="helpers")
            self.assertEqual(page["references"][0]["reference"]["id"], "own/half.ts#L1")
            reason = self.state(page, "helpers")["reason"]
            self.assertIn("own/half.ts (syntax error; the functions of the damaged part can be absent)", reason)
            self.assertIn("own/latin.js (not a readable JavaScript file)", reason)

    def test_an_installed_package_is_no_project_file(self):
        self.put("node_modules/x/a.js", "function weldSeam() {}\n")
        self.put("own/b.js", "function weldSeam() {}\n")
        self.assertEqual(self.ids("weld seam", source="helpers"), ["own/b.js#L1"])


class SharedNameTests(PassageProject):
    """An identifier that many functions name does not separate them."""

    def seals(self, count):
        for number in range(count):
            self.put(f"a/m{number:02}.py", f"def seal_{number}(data):\n    '''Return the SHA-256 of a row.'''\n")

    def test_a_common_identifier_gives_the_order_to_the_other_words(self):
        self.put("z/check.py", "def compare_all(path):\n    '''Read a manifest and compare the digest of each listed file.'''\n"
                 "    return sha(path, 256)\n")
        for count, first in ((40, "a/m00.py#L1"), (41, "z/check.py#L1")):
            with self.subTest(count=count):
                self.seals(count)
                page = self.ask("read a manifest and verify the SHA-256 of each listed file", "--limit", "all", source="helpers")
                self.assertEqual((page["total"], page["references"][0]["reference"]["id"]), (count + 1, first))
        self.assertEqual(page["references"][0]["match"]["reason"], "the passage holds read, manifest, sha, 256, listed, file")
        self.assertIn("the passage holds sha, 256", page["references"][1]["match"]["reason"])

    def test_an_identifier_alone_and_a_rare_identifier_stay_first(self):
        self.seals(45)
        page = self.ask("SHA-256", "--limit", "all", source="helpers")
        self.assertEqual((page["total"], [row for row in page["references"] if "the passage holds" in row["match"]["reason"]]), (45, []))
        self.put("z/pump.py", "def set_pump(rate):\n    '''Set the dosing pump DP-3.'''\n")
        self.assertEqual(self.ids("read the SHA-256 of the pump DP-3", source="helpers")[0], "z/pump.py#L1")

    def test_the_other_words_separate_equal_names(self):
        self.put("a/one.py", "def start_mixer():\n    '''Start the mixer M-20.'''\n")
        self.put("b/two.py", "def drain_mixer():\n    '''Drain the tank of the mixer M-20.'''\n")
        page = self.ask("drain the tank of M-20", source="helpers")
        self.assertEqual([row["reference"]["id"] for row in page["references"]], ["b/two.py#L1", "a/one.py#L1"])
        self.assertTrue(page["references"][0]["match"]["reason"].endswith("; the passage also holds drain, tank"))

    def test_a_restriction_on_a_common_name_stays(self):
        self.put("docs/log.md", "".join(f"- Mixer M-20 ran in shift {number}.\n" for number in range(60))
                 + "- Do not open the hatch of mixer M-20.\n- The hatch is grey.\n")
        page = self.ask("paint the hatch of M-20", "--limit", "all")
        self.assertIn("Do not open the hatch of mixer M-20.", json.dumps(page["context"]["exclusions"]))
        self.assertEqual((page["references"][0]["reference"]["id"], page["total"]), ("docs/log.md#L61", 62))


@unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "each folder is open for this user")
class ClosedFolderTests(PassageProject):
    def setUp(self):
        super().setUp()
        for name in ("a/x.md", "b/y.md", "c/z.md"):
            self.put(name, "The kiln door has a seal.\n")

    def close(self, name, mode=0):
        path = self.project / name
        path.chmod(mode)
        self.addCleanup(path.chmod, 0o755)

    def page(self, *names, source="documents"):
        """Check the found files of an incomplete search, and return its reason."""
        page = self.ask("kiln door seal", source=source)
        self.assertEqual(sorted(row["reference"]["id"] for row in page["references"]), [name + "#L1" for name in names])
        self.assertEqual(self.state(page, source)["outcome"], "incomplete")
        return self.state(page, source)["reason"]

    def test_a_tracked_file_in_a_closed_folder_is_named(self):
        self.git("init", "-q")
        self.git("add", "-A")
        self.close("b")
        reason = self.page("a/x.md", "c/z.md")
        self.assertIn("b/y.md (file unavailable)", reason)
        self.assertIn("b (folder unavailable)", reason)

    def test_a_closed_folder_with_new_files_is_named_from_the_project(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        self.put("d/\u00e9t\u00e9/w.md", "The kiln door has a seal.\n")
        self.close("d/\u00e9t\u00e9")
        reason = self.page("a/x.md", "b/y.md", "c/z.md")
        self.assertIn("d/\u00e9t\u00e9 (folder unavailable)", reason)
        self.assertNotIn(self.project.name + "/d", reason)

    def test_a_folder_without_git_and_a_folder_that_only_lists_its_names(self):
        self.close("b")
        self.assertIn("b (folder unavailable)", self.page("a/x.md", "c/z.md"))
        (self.project / "b").chmod(0o755)
        self.put("b/deep/v.md", "The kiln door has a seal.\n")
        (self.project / "b").chmod(0o444)
        self.assertIn("b/y.md (file unavailable)", self.page("a/x.md", "c/z.md"))
        self.put("scripts/kiln.py", "def kiln_door_seal(): pass\n")
        self.put("own/kiln.py", "def kiln_door_seal(): pass\n")
        self.close("scripts", 0o444)
        self.assertEqual(self.page("own/kiln.py", source="helpers").count("scripts/kiln.py"), 1)
        self.git("init", "-q")
        self.put(".gitignore", "scripts/\n")
        self.assertIn("scripts/kiln.py", self.page("own/kiln.py", source="helpers"))

    def test_a_link_into_a_closed_folder_keeps_the_other_files(self):
        (self.project / "a/link.md").symlink_to("../b/y.md")
        (self.root / "far/near").mkdir(parents=True)
        (self.root / "far/near/u.md").write_text("The kiln door has a seal.\n")
        (self.project / "a/far.md").symlink_to(self.root / "far/near/u.md")
        self.close("../far")
        self.close("b")
        for name in ("folder", "checkout"):
            with self.subTest(name):
                reason = self.page("a/x.md", "c/z.md")
                self.assertIn("a/link.md", reason)
                self.assertIn("a/far.md (link leaves the project)", reason)
            self.git("init", "-q")

    def test_an_absent_tracked_file_leaves_the_search_complete(self):
        self.git("init", "-q")
        self.git("add", "-A")
        shutil.rmtree(self.project / "b")
        page = self.ask("kiln door seal")
        self.assertEqual((page["total"], self.state(page, "documents")["outcome"]), (2, "complete_with_results"))
        self.put("b", "a file in the place of the folder")
        page = self.ask("kiln door seal")
        self.assertEqual((page["total"], self.state(page, "documents")["outcome"]), (2, "complete_with_results"))


class StoredWordsTests(PassageProject):
    def setUp(self):
        super().setUp()
        self.path = self.put("docs/a.md", "The boiler pressure is 4 bar.\n")
        self.put("docs/b.md", "The boiler door is green.\n")

    def files(self):
        return sorted((self.cache / "engineering-skills/recall").glob("*"))

    def test_a_second_call_reads_only_a_changed_file(self):
        first = self.words("boiler pressure")
        with patch.object(passages, "read_file", side_effect=AssertionError("read again")):
            again = passages.Passages(self.store, "documents")
        self.assertEqual(set(again.files), {"docs/a.md", "docs/b.md"})
        self.assertEqual(self.words("boiler pressure"), first)
        [stored] = self.files()
        self.assertEqual((stored.stat().st_mode & 0o777, stored.parent.stat().st_mode & 0o777), (0o600, 0o700))
        before = self.path.stat()
        self.path.write_text("The boiler pressure is 9 bar.\n")
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        page = self.ask("boiler pressure")
        self.assertIn("9 bar", page["references"][0]["finding"])
        self.assertNotIn("4 bar", json.dumps(page))
        read = passages.read_file
        self.put("docs/b.md", "The boiler door is red.\n")
        with patch.object(passages, "read_file", side_effect=read) as reader:
            passages.Passages(self.store, "documents")
        self.assertEqual([call.args[2] for call in reader.call_args_list], ["docs/b.md"])

    def test_the_reply_states_the_files_of_the_call(self):
        def reading():
            row = dict(self.state(self.ask("boiler pressure"), "documents")["reading"])
            self.assertGreaterEqual(row.pop("seconds"), 0)
            return row

        self.assertEqual([reading(), reading()], [dict(files_read=2, files_stored=0), dict(files_read=0, files_stored=2)])
        self.put("docs/b.md", "The boiler door is red.\n")
        self.assertEqual(reading(), dict(files_read=1, files_stored=1))
        self.path.unlink()
        self.assertEqual(reading(), dict(files_read=0, files_stored=1))

    def test_a_recorded_name_is_compared_once_for_each_word(self):
        for number in range(30):
            self.put(f"docs/n{number}.md", f"The boiler pressure rises in shift {number}.\n")
        index = passages.Passages(self.store, "documents")
        with patch.object(index, "compared", side_effect=index.compared) as compared:
            hits, _ = passages.search(index, PassageMatch(["boiler pressure"]))
            self.assertEqual(sum(passages.names_in(hit, "boiler pressure") for hit in hits), 31)
        self.assertEqual(sorted(call.args[0] for call in compared.call_args_list), ["boiler", "pressure"])

    def test_a_new_version_of_one_source_keeps_the_words_of_the_other(self):
        self.put("a.py", "def boiler(): pass\n")
        for source in passages.SUFFIXES:
            passages.Passages(self.store, source)
        with patch.dict(passages.VERSIONS, helpers=passages.VERSIONS["helpers"] + 1):
            self.assertEqual([passages.Passages(self.store, source).reading["files_read"] for source in ("documents", "helpers")], [0, 1])

    def test_a_removed_and_an_ignored_file_give_no_row(self):
        self.git("init", "-q")
        self.assertEqual(len(self.ids("boiler")), 2)
        self.path.unlink()
        self.assertEqual(self.ids("boiler"), ["docs/b.md#L1"])
        self.put(".gitignore", "docs/b.md\n")
        self.assertEqual(self.ids("boiler"), [])

    def test_a_damaged_or_foreign_cache_changes_no_reply(self):
        first = self.words("boiler pressure")
        [stored] = self.files()
        good = stored.read_bytes()
        for content in (b"", good[:-20], good.replace(b"boiler", b"broken"), b'{"version":1,"files":{"docs/a.md":5}}', b"\xff\xfe"):
            stored.write_bytes(content)
            self.assertEqual(self.words("boiler pressure"), first)
            self.assertEqual(stored.read_bytes(), good)

    def test_a_cache_without_write_permission_changes_no_reply(self):
        first = self.words("boiler pressure")
        shutil.rmtree(self.cache)
        self.cache.write_text("a file in the place of the folder")
        self.assertEqual(self.words("boiler pressure"), first)

    def test_two_projects_keep_their_own_words(self):
        self.ask("boiler")
        other = self.root / "other"
        (other / "docs").mkdir(parents=True)
        (other / "docs/a.md").write_text("The turbine is loud.\n")
        self.assertEqual(set(passages.Passages(Store(other), "documents").vocabulary), {"turbine", "loud"})
        self.assertEqual((len(self.files()), len(self.ids("boiler"))), (2, 2))

    def test_a_search_of_the_tasks_writes_no_cache(self):
        before = sorted(self.project.rglob("*"))
        self.cli("recall", "boiler pressure")
        self.assertFalse(self.cache.exists())
        self.ask("boiler pressure", "--source", "helpers")
        self.assertEqual((sorted(self.project.rglob("*")), len(self.files())), (before, 1))

    def test_a_file_that_changes_during_the_search_gives_no_old_text(self):
        search, texts = passages.search, iter(["The boiler pressure is 5 bar.\n", "The boiler pressure is 6 bar.\n"])

        def change(index, ask):
            hits = search(index, ask)
            if text := next(texts, None):
                self.path.write_text(text)
            return hits

        def page():
            return operations.recall_page(self.store, self.store.snapshot(), "boiler pressure", sources=["documents"])

        with patch.object(passages, "search", side_effect=change):
            found = page()
        self.assertNotIn("finding", found["references"][0])
        self.assertIn("changed during the search", found["references"][0]["reason"])
        self.assertEqual(self.state(found, "documents")["outcome"], "incomplete")
        texts = iter(["The boiler pressure is 7 bar.\n"])
        with patch.object(passages, "search", side_effect=change):
            found = page()
        self.assertEqual((found["references"][0]["finding"], self.state(found, "documents")["outcome"]),
                         ("The boiler pressure is 7 bar.", "complete_with_results"))


class WordTests(unittest.TestCase):
    def test_words_of_names_and_scripts(self):
        for text, words in {"PassageMatch": ["passagematch", "passage", "match"], "eng_sk_recall": ["eng", "sk", "recall"],
                            "the M-020": ["m", "20"], "R\u00e9servoir": ["reservoir"], "HTTPServer": ["httpserver", "http", "server"],
                            "at 10.0.0.1:80, http://10.0.0.2/8.": ["10.0.0.1", "80", "http", "10.0.0.2", "8"],
                            "10.0.0.1-10.0.0.9": ["10.0.0.1", "10.0.0.9"], "255.255.255.255": ["255.255.255.255"],
                            "256.1.1.7": ["256", "1", "1", "7"], "1.2.3.4.5": ["1", "2", "3", "4", "5"], "4.2.1": ["4", "2", "1"],
                            "v1.2.3.4": ["v", "1.2.3.4"], "\u572810.20.30.41\u4e0a": ["\u5728", "10.20.30.41", "\u4e0a"], "2026.12.25": ["2026", "12", "25"],
                            "\u6c34\u6cf5\u505c\u6b62": ["\u6c34\u6cf5\u505c\u6b62"], "of the": []}.items():
            with self.subTest(text=text):
                self.assertEqual(passages.text_words(text), words)

    def test_the_lines_of_each_kind_of_passage(self):
        rows = passages.document_passages("a.md", "# T\r\nx y\r\nz\r\n- one\r\n  two\r\n1. three\r\n|a|b|\r\n|c|d|\r\n```\r\n# no\r\n\r\n- no\r\n```\r\n## U\r\nend")
        self.assertEqual([row[:2] for row in rows], [[1, 1], [2, 3], [4, 5], [6, 6], [7, 7], [8, 8], [9, 13], [14, 14], [15, 15]])
        self.assertEqual(rows[-1][3], ["t", "u", "a", "md"])

    def test_the_first_and_the_last_line_of_a_block_of_code(self):
        for text, spans in {
                "Intro\n\n```inline``` text\n\nThe lathe.\n\nThe mill.": [[1, 1], [3, 3], [5, 5], [7, 7]],
                "````md\n```\n\nx\n```\n\n````\n\nend": [[1, 7], [9, 9]],
                "```\na\n\n```sh\n\nb\n``` \n\nend": [[1, 7], [9, 9]],
                "~~~ a `b` ```\n\n```\n\n~~~~\n\nend": [[1, 5], [7, 7]],
                "- one\n  ```\n\n  x\n  ```\n\nend": [[1, 5], [7, 7]],
                "```\n\nno end": [[1, 3]]}.items():
            with self.subTest(text=text):
                self.assertEqual([row[:2] for row in passages.document_passages("a.md", text)], spans)


if __name__ == "__main__":
    unittest.main()
