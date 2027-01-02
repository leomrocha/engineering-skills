"""Suggestions for requests that no route pattern matches, and stop orders in two languages."""

from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import cli, operations
from harness.requests import discipline_matches, disciplines, suggest
from harness.state import Store


def process_seconds(read, text):
    """The least time of three calls. It counts this process only: another program does not change the result."""
    times = []
    for _ in range(3):
        start = time.process_time()
        read(text)
        times.append(time.process_time() - start)
    return min(times)


class SuggestionTests(unittest.TestCase):
    def test_keyword_matches_precede_rank_and_ordinary_language_suppression(self):
        motor = "The MOTOR appears in the film. The motor appears again."
        self.assertEqual(discipline_matches(motor), [
            dict(id="mechanical-engineer", strong=[], weak=["motor"]),
            dict(id="electrical-engineer", strong=[], weak=["motor"]),
        ])
        self.assertEqual(disciplines(motor), [])
        self.assertIsNone(suggest(motor, limit=None, complete=True))
        gearbox = "Why does the gearbox appear in the film?"
        self.assertEqual(discipline_matches(gearbox), [dict(id="mechanical-engineer", strong=["gearbox"], weak=[])])
        self.assertEqual(disciplines(gearbox), [dict(id="mechanical-engineer", score=2, terms=["gearbox"], strong=True)])
        self.assertIsNone(suggest(gearbox, limit=None, complete=True))
        preload = "The bolt preload and the separate BOLT."
        self.assertEqual(discipline_matches(preload), [dict(id="mechanical-engineer", strong=["bolt preload"], weak=["bolt"])])
        self.assertEqual(disciplines(preload), [dict(id="mechanical-engineer", score=2, terms=["bolt preload"], strong=True)])

    def test_question_types_and_disciplines_in_two_languages(self):
        for prompt, kind, role in (
            ("Why does the worker send the same Kafka message twice after a deploy?", "cause", "software-engineer"),
            ("Pourquoi le disjoncteur saute-t-il au démarrage du moteur ?", "cause", "electrical-engineer"),
            ("Should we use a spur gear or a helical gear at 3000 rpm?", "design", "mechanical-engineer"),
            ("Vaut-il mieux un mur de soutènement ou un talus près de la route ?", "design", "civil-engineer"),
            ("The datasheet says 4.7 uF but the schematic shows 10 uF for the same capacitor", "value", "electronics-engineer"),
            ("La note de calcul donne 12 kN et l'essai donne 9 kN pour cette poutre, laquelle croire ?", "value", "structural-engineer"),
            ("Why do the neurones of the control group fire later?", "cause", None),
        ):
            with self.subTest(prompt=prompt):
                result = suggest(prompt)
                self.assertEqual(result["question_type"], kind)
                roles = [row["id"] for row in result["disciplines"]]
                self.assertIn(role, roles) if role else self.assertEqual(roles, [])

    def test_ordinary_requests_give_no_suggestion(self):
        for prompt in ("Which film should we watch tonight?", "Why is the sky blue?", "Merci, à demain !",
                       "Write a poem about a bridge and a broken beam of light", "Quel gâteau choisir pour un anniversaire ?",
                       "Bearing in mind the cost, which hotel is better?", "How long should I cook 500 g of pasta?"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(suggest(prompt))

    def test_long_text_takes_bounded_time(self):
        for part in ("sensor ", "a-b ", "or ", "which one is the ", "12 mm, ", "l'", "x", "\n", "- - "):
            with self.subTest(part=part):
                # suggest reads 40,000 characters of a longer text. Both lengths stay inside this part.
                for read, length in ((suggest, 40_000), (operations.classify_prompt, 8_000)):
                    short, long = (process_seconds(read, (part * length)[:size]) for size in (length // 10, length))
                    # Ten times the text takes about ten times the time. A pattern that reads the text again from each
                    # position takes up to one hundred times the time. The floor of 10 ms covers the start of a call.
                    self.assertLess(long, 20 * max(short, .01), read.__name__)

    def test_a_question_after_a_long_introduction_is_read(self):
        question = "Why does the pump bearing overheat?"
        for length in (0, 4_000, 30_000):
            with self.subTest(length=length):
                result = suggest("hello " * (length // 6) + question)
                self.assertEqual((result["question_type"], "characters_total" in result), ("cause", False))

    def test_classifying_one_whitespace_run_takes_bounded_time(self):
        clause = "Review bay 04"
        restriction = "without changing bay 05."
        prompts = [clause + " " * size + restriction for size in (600, 6000)]
        short, long = [process_seconds(operations.classify_prompt, text) for text in prompts]
        self.assertLess(long, 20 * max(short, .01))

        for tail in (" and stop the drawing export.", " and review bay 05.", " without reading bay 05."):
            with self.subTest(tail=tail):
                normalized = lambda parts: [" ".join(part.split()) for part in parts]
                compact = clause + tail
                padded = clause + " " * 6000 + tail
                for split in (operations.stop_parts, lambda text: operations.request_names(text)[0]):
                    self.assertEqual(normalized(split(padded)), normalized(split(compact)))

    def test_the_hook_reads_the_final_question_of_a_long_request(self):
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, XDG_STATE_HOME=str(Path(work).resolve() / "state")):
            project = Path(work).resolve() / "project"
            project.mkdir()
            store = Store(project)
            with patch.object(operations.local_models, 'classify_detailed', return_value={'batches': []}):
                text = operations.request_suggestion(store, "word " * 9000 + "Why does the shaft break?")
                self.assertIn("Possible disciplines: mechanical-engineer", text)
                self.assertIn("Question type: cause", text)
                self.assertNotIn("reads the first", text)

    def test_a_request_in_another_language_names_the_languages_of_the_stop_patterns(self):
        with tempfile.TemporaryDirectory() as work, patch.dict(os.environ, XDG_STATE_HOME=str(Path(work).resolve() / "state")):
            project = Path(work).resolve() / "project"
            project.mkdir()
            store = Store(project)
            for prompt in ("Pare tudo", "H\u00f6r auf", "Ferma subito tutto il lavoro", "Interrompi il lavoro"):
                with self.subTest(prompt=prompt):
                    self.assertTrue(operations.request_suggestion(store, prompt).startswith(operations.LANGUAGE_NOTICE))
                    self.assertTrue(operations.prompt_route(store, prompt)["hookSpecificOutput"]["additionalContext"]
                                    .startswith(operations.LANGUAGE_NOTICE))
            spanish = operations.prompt_route(store, "Detén todo el trabajo ahora mismo")
            route = json.loads(spanish["hookSpecificOutput"]["additionalContext"].split("Routing decision: ", 1)[1])
            self.assertEqual(route["operation"], "stop all work")
            for prompt in ("Go ahead", "Commit changes", "Bon travail", "Tr\u00e8s bien", "Undo", "harness/cli.py", "Merci beaucoup", "ok", "42", "Continuez", "Il pleut"):
                with self.subTest(prompt=prompt):
                    self.assertIsNone(operations.request_suggestion(store, prompt))
            cli.control(store, "/eng_sk_hook off")
            self.assertIsNone(operations.request_suggestion(store, "Pare tudo"))

    def test_the_notice_stays_away_from_english_and_french_requests(self):
        rows = [json.loads(line) for line in (ROOT / "kb/request-examples.jsonl").read_text(encoding="utf-8").splitlines() if line]
        noticed = [row["text"] for row in rows if not operations.language_covered(row["text"]) and not suggest(row["text"])]
        self.assertLessEqual(len(noticed), len(rows) // 100, noticed)

    def test_a_cut_states_the_characters_read_and_the_total(self):
        question = "Why does the pump bearing overheat?"
        late = "hello " * 10_000 + question
        self.assertEqual(suggest(late), dict(question_type=None, disciplines=[], characters_read=40_000, characters_total=len(late)))
        self.assertEqual(suggest(late, None), suggest(question))
        self.assertEqual(suggest(question + " " + "x" * 100, 35), dict(suggest(question), characters_read=35, characters_total=136))
        self.assertNotIn("characters_total", suggest(question, 35))
        for limit in (0, -1, True, "all"):
            with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "limit"):
                suggest(question, limit)

    def test_each_term_matches_whole_and_no_common_word(self):
        common = "de la le les un une et ou the a of for with is in on avec pour dans sur que qui it this mon ma my"
        self.assertEqual(disciplines(common), [])

    def test_stop_orders_in_two_languages(self):
        for prompt in ("Arrête tout.", "Arrêtez tout maintenant !", "Stop everything", "stop all work now", "Stoppe toutes les tâches"):
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.classify_prompt(prompt)["operation"], "stop all work")
        for prompt in ("Stop it.", "Arrête ça", "arrête", "stop, ne continue pas", "Stop now, please"):
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.classify_prompt(prompt)["operation"], "clarify stop target")
        for prompt in ("Annule cette tâche", "Laisse tomber le travail en cours", "Arrête la migration de la base", "drop this task"):
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.classify_prompt(prompt)["intent"], "stop")

    def test_explicit_chat_and_global_stop_scopes(self):
        chat = operations.classify_prompt("STOP", {"current_task": {"scope": "goal other"}})
        self.assertEqual((chat["operation"], chat["subject"]), ("stop current chat", "current chat"))
        global_stop = operations.classify_prompt("STOP ALL APPLY")
        self.assertEqual((global_stop["operation"], global_stop["subject"]), ("stop all work", "all work"))

    def test_usage_restriction_stays_with_an_independent_stop(self):
        for separator in (". ", " and "):
            with self.subTest(separator=separator):
                route = operations.classify_prompt("Stop using the cache" + separator + "stop the job.")
                self.assertEqual(route["subject"], "the job")
                self.assertIn("Stop using the cache", route["constraints"])

    def test_stop_order_with_a_reason_stays_a_stop_order(self):
        for prompt in ("Stoppe la migration. Je dois vérifier la sauvegarde.", "Please halt the refactor. I want to look first.",
                       "Could you pause what you're doing for now, thanks", "ok that's enough, put the pencil down",
                       "veuillez interrompre la tâche", "halte, tu modifies le mauvais fichier"):
            with self.subTest(prompt=prompt):
                route = operations.classify_prompt(prompt)
                self.assertTrue(route["intent"] == "stop" or route["operation"] == "clarify stop target", route)

    def test_words_that_are_no_stop_order(self):
        for prompt in ("Drop the ball in the garden", "Cancel culture in the media", "Laisse tomber une balle de 2 m",
                       "Ne t'arrête pas.", "Do not stop.", "Stop using abbreviations", "Stop using the cache",
                       "Arrête d'utiliser des abréviations", "Cesse d'utiliser le cache"):
            with self.subTest(prompt=prompt):
                route = operations.classify_prompt(prompt)
                self.assertTrue(route is None or route["intent"] not in {"stop", "ambiguous"}, route)

    def test_work_stop_orders_in_four_more_languages_and_independent_counterexamples(self):
        cases = (
            ("Detén el proceso de importación.", "stop affected work"),
            ("Cancela todos los trabajos.", "stop all work"),
            ("全てのタスクを停止してください。", "stop all work"),
            ("この処理を中止してください。", "stop affected work"),
            ("Зупини всі процеси.", "stop all work"),
            ("Скасуйте завдання перевірки.", "stop affected work"),
            ("停止渲染任务。", "stop affected work"),
            ("取消所有任务。", "stop all work"),
        )
        for prompt, operation in cases:
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.classify_prompt(prompt)["operation"], operation)
                self.assertEqual(operations.request_work(prompt)["permissions"]["cancellation"]["state"], "requested")
        for prompt in ("No detengas el proceso de importación.", "No canceles la cultura.",
                       "「全てのタスクを停止してください」", "この作業を停止しないでください。",
                       "Не зупиняй процес.", "不要停止任务。", "“停止渲染任务”",
                       "¿Cancela la tarea de importación?", "停止渲染任务？"):
            with self.subTest(prompt=prompt):
                route = operations.classify_prompt(prompt)
                self.assertNotEqual((route or {}).get("intent"), "stop")
        for prompt in ("Cancela todas las tareas del equipo A.", "チームAの全ての作業を停止してください。",
                       "Зупини всі процеси команди А.", "停止整个导入任务。", "取消所有运行任务。"):
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.classify_prompt(prompt)["operation"], "stop affected work")

    def test_french_negation_is_a_constraint(self):
        clauses, constraints, _ = operations.active_clauses("Ne modifie rien. Corrige le schéma.")
        self.assertEqual((clauses, constraints), (["Corrige le schéma"], ["Ne modifie rien"]))


class HookTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        environment = patch.dict(os.environ, XDG_STATE_HOME=str(root / "state"))
        environment.start()
        self.addCleanup(environment.stop)
        project = root / "project"
        (project / ".engineering-skills").mkdir(parents=True)
        self.store = Store(project)

    def hook(self, prompt):
        with redirect_stderr(io.StringIO()):
            return cli.prompt_hook(self.store, dict(hook_event_name="UserPromptSubmit", prompt=prompt))

    def hook_work(self, prompt):
        observed = []
        original = operations.request_work

        def record(*args, **kwargs):
            result = original(*args, **kwargs)
            observed.append(result)
            return result

        with patch.object(operations, "request_work", side_effect=record):
            self.hook(prompt)
        self.assertTrue(observed)
        return [row["permissions"]["edit"] for row in observed]

    def test_hook_preserves_final_edit_restrictions_and_quotation_scope(self):
        for count in (1, 1800):
            for separator in ("", ". ", "\n"):
                prompt = "Explain this " + "detail é " * count + separator + "No edits."
                with self.subTest(count=count, separator=separator):
                    self.assertTrue(any(row["state"] == "refused" for row in self.hook_work(prompt)))
        for ending in ("NO EDITS.", "no   edits."):
            with self.subTest(ending=ending):
                self.assertTrue(any(row["state"] == "refused" for row in self.hook_work("Explain this " + ending)))
        for prompt in ('Explain this "No edits."', "Explain why there are no edits.",
                       "Explain why there are NO EDITS.", "Explain why there are  no edits."):
            with self.subTest(prompt=prompt):
                self.assertTrue(all(row["state"] == "not_stated" for row in self.hook_work(prompt)))
        permission = self.hook_work("Edit the report and explain it No edits.")[0]
        self.assertEqual(permission["state"], "limited")
        self.assertTrue(permission["requested"])
        self.assertTrue(permission["refused"])

    def test_hook_adds_the_suggestion_and_blocks_nothing(self):
        prompt = "Why does the gearbox run 30 degrees hotter since the rebuild?"
        reply = self.hook(prompt)
        text = reply["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("decision", reply)
        for part in ("mechanical-engineer", "Question type: cause", "grants no permission", "The owner decides"):
            self.assertIn(part, text)
        summary, annotation = text.split(" Message access: ", 1)
        summary, writer = summary.split(" Writer instructions: ", 1)
        self.assertNotIn(prompt, summary)
        self.assertNotIn("message_interpretation", text)
        self.assertEqual(json.loads(writer)["responses"][0]["question"], prompt)
        access = json.loads(annotation)
        self.assertEqual(access["text_characters"], len(prompt))
        self.assertEqual(access["source_spans"], [dict(start=0, end=len(prompt))])
        work, suggestion = summary.split("\n", 1)
        self.assertTrue(work.startswith("Work instructions: "))
        self.assertLess(operations.hook_size(operations.hook_context(suggestion)), 700)

    def test_normal_hook_reads_final_question_with_classifier_missing(self):
        prompt = "word " * 9000 + "Why does the shaft break?"
        with patch.object(operations.local_models, 'classify_detailed',
                          return_value={'state': 'missing', 'batches': []}) as model:
            reply = self.hook(prompt)
        self.assertIn('Question type: cause', reply['hookSpecificOutput']['additionalContext'])
        self.assertEqual(model.call_args.args[0], prompt)
        self.assertNotIn('decision', reply)

    def test_hook_switch_removes_the_suggestion(self):
        cli.control(self.store, "/eng_sk_hook off")
        self.assertEqual(self.hook("Why does the gearbox run 30 degrees hotter since the rebuild?"), {})

    def test_quoted_text_gives_no_suggestion(self):
        self.assertEqual(self.hook('"Why does the gearbox run hot?"'), {})


if __name__ == "__main__":
    unittest.main()
