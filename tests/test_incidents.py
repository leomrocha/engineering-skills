import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from harness import incidents


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        (self.root / ".engineering-skills").mkdir(mode=0o700)
        (self.root / "_local").mkdir(mode=0o700)
        self.config = self.root / ".engineering-skills/capture.json"
        self.log = self.root / "_local/incidents.md"
        self.log.touch(mode=0o600)
        self.store = SimpleNamespace(project=self.root, session="session-a", key="project-a", base=self.root / "base")
        self.configure(True)

    def tearDown(self):
        self.temp.cleanup()

    def configure(self, active, path="_local/incidents.md"):
        self.config.write_text(json.dumps({"enabled": active, "path": path}), encoding="utf-8")
        self.config.chmod(0o600)

    def test_append_is_framed_and_keeps_raw_text_out(self):
        event_id = incidents.emit(self.store, "interaction.signal", signal="wrong_result", severity=2,
                                  ordinal=1, start=10, end=15, source_event_id="host-1")
        self.assertIsNotNone(event_id)
        raw = self.log.read_text(encoding="utf-8")
        self.assertTrue(raw.startswith("\nENGSK-INCIDENT v1 "))
        self.assertTrue(raw.endswith(" END\n"))
        self.assertNotIn("raw user sentence", raw)
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        self.assertEqual(rows[0]["event_id"], event_id)
        self.assertEqual(rows[0]["session"], "session-a")
        self.assertEqual(rows[0]["project"], "project-a")

    def test_a_no_break_space_stays_and_a_line_break_writes_no_event(self):
        value = "10\u202f000 l/min\u00a0: refused"
        self.assertIsNotNone(incidents.emit(self.store, "interaction.signal", reason=value))
        self.assertIsNone(incidents.emit(self.store, "interaction.signal", reason="line 1\nline 2"))
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual((diagnostics, [row["reason"] for row in rows]), ([], [value]))

    def test_reader_ignores_markdown_and_deduplicates_retry(self):
        event = dict(event_id="stable", project="project-a", session="session-a", kind="submission",
                     captured_at="first", source_event_id="host-1")
        frame = "ENGSK-INCIDENT v1 " + json.dumps(event) + " END\n"
        retry = dict(event, captured_at="later", received_at="later too", duration_ms=13)
        self.log.write_text("# Existing register\n\n" + frame + "\n" +
                           "ENGSK-INCIDENT v1 " + json.dumps(retry) + " END\n", encoding="utf-8")
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(len(rows), 1)
        self.assertEqual(diagnostics, [])

    def test_reader_preserves_material_conflict_and_incomplete_frame(self):
        first = dict(event_id="same", project="project-a", kind="submission", captured_at="one")
        second = dict(first, outcome="blocked", captured_at="two")
        self.log.write_text("ENGSK-INCIDENT v1 " + json.dumps(first) + " END\n" +
                           "ENGSK-INCIDENT v1 " + json.dumps(second) + " END\n" +
                           "ENGSK-INCIDENT v1 {partial\n", encoding="utf-8")
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(len(rows), 2)
        self.assertTrue(any("conflicting" in row for row in diagnostics))
        self.assertTrue(any("incomplete" in row for row in diagnostics))

    def test_disabled_and_invalid_config_never_append(self):
        self.configure(False)
        self.assertFalse(incidents.enabled(self.store))
        self.assertIsNone(incidents.emit(self.store, "submission"))
        self.configure(True, "../outside.md")
        self.assertFalse(incidents.enabled(self.store))
        self.assertIsNone(incidents.emit(self.store, "submission"))
        self.assertEqual(self.log.read_bytes(), b"")

    def test_symlink_destination_is_rejected(self):
        outside = self.root / "outside.md"
        outside.touch(mode=0o600)
        self.log.unlink()
        self.log.symlink_to(outside)
        self.assertFalse(incidents.enabled(self.store))
        self.assertIsNone(incidents.emit(self.store, "submission"))
        self.assertEqual(outside.read_bytes(), b"")

    def test_direct_signal_rules_exclude_neutral_terms_and_metric_examples(self):
        prompts = (
            "EXECUTE the Bay IFC reconstruction correction.",
            "Example: you used the wrong drawing.",
            "Metric: the wrong drawing ratio is 2.0.",
            "`I give up. You used the wrong drawing.`",
        )
        for prompt in prompts:
            with self.subTest(prompt=prompt):
                self.assertEqual(incidents.signal_matches(prompt), [])
        self.assertEqual(incidents.signal_matches("You used the wrong drawing.")[0]["signal"], "wrong_result")
        for prompt in ("I'm exhausted.", "I give up.", "I got tired and angry.",
                       "I am enraged.", "Fuckgin useless idiot."):
            self.assertTrue(any(row["severity"] == 4 for row in incidents.signal_matches(prompt)), prompt)

    def test_signals_read_english_and_french_and_no_technical_sentence(self):
        for prompt in ("The furious wind load useless member check", "Incompetent rock at 5 m", "The raging river scour",
                       "C'est inutile de souder ici ?", "Le moment nul au n\u0153ud", "V\u00e9rifie si c'est faux", "Le vent furieux"):
            with self.subTest(prompt=prompt):
                self.assertEqual(incidents.signal_matches(prompt), [])
        for prompt, signal in (("You are useless.", "insult"), ("I'm furious", "rage"), ("Tu t'es tromp\u00e9 de plan", "wrong_result"),
                               ("Tu as oubli\u00e9 le toit", "missing_work"), ("Je n'ai pas autoris\u00e9 \u00e7a", "unauthorized_action"),
                               ("Je te l'ai d\u00e9j\u00e0 dit", "repeat_order"), ("J'en ai marre", "frustration"),
                               ("Je suis furieux", "rage"), ("Tu es nul", "insult")):
            with self.subTest(prompt=prompt):
                self.assertEqual([row["signal"] for row in incidents.signal_matches(prompt)], [signal])
        self.assertEqual(incidents.SIGNAL_LANGUAGES, ("en", "fr"))

    def test_a_correction_without_an_insult_gives_a_signal(self):
        for text in ("You were not supposed to touch the drawing.", "THE PUMP you added is NOT accepted", "I had already answered that question.",
                     "This is not what we agreed.", "You have not shown the table.", "bbbut I want one pump, not two", "Nobody asked you to rename the folder.",
                     "Why do you keep changing the units?!", "That is also a violation", "Your answer is wrong.", "Do what I ordered!",
                     "Je n'ai jamais demandé de résumé.", "Tu n'as pas suivi ma consigne.", "Combien de fois dois-je le dire ?", "Ta réponse est fausse."):
            with self.subTest(text=text):
                self.assertTrue(incidents.signal_matches(text))

    def test_technical_text_client_text_and_a_supplier_give_no_signal(self):
        for text in ("You cannot weld aluminium to steel with this process.", "This is a violation of the minimum edge distance.",
                     "I asked the supplier for the certificate.", "The controller ignored the command of the operator.",
                     "But I want a tolerance of 0.1 mm on the bore.", "That is not the maximum load, it is the mean load.",
                     "<bash-stdout>you ignored my order</bash-stdout>", "[Request interrupted by user for tool use]",
                     "La mesure est fausse si le capteur est froid.", "Non, le palier est en bronze."):
            with self.subTest(text=text):
                self.assertEqual(incidents.signal_matches(text), [])

    def test_a_direct_correction_without_a_word_of_blame_gives_a_signal(self):
        for text in ("That is not the file I named.", "You put the bearing on the wrong side.", "I ordered M8 bolts and you wrote M6.",
                     "Why is this still in the plan after I refused it?", "Your table leaves out the third load case that I listed.",
                     "Undo that, nobody wanted a new branch.", "The numbers you gave me are from the old report, use the ones I sent.",
                     "You answered another question.", "This was supposed to be a plan, not code.", "It is again the same mistake as yesterday.",
                     "Stop changing my wording.", "Tu as modifié le plan sans mon accord.", "Ce n'est pas la pièce que j'avais nommée.",
                     "Je t'avais demandé de ne pas toucher à ce fichier.", "Vous avez supprimé la mauvaise ligne.",
                     "This is exactly what I asked you not to do."):
            with self.subTest(text=text):
                self.assertTrue(incidents.signal_matches(text))

    def test_praise_a_condition_and_a_statement_on_a_machine_give_no_signal(self):
        for text in ("That is exactly what I asked for, thank you.", "This is what we wanted. Continue with the next part.",
                     "The service must stop creating files when the disk is full.", "The controller must stop making changes when my key is absent.",
                     "If your password is wrong, the server returns 401. Document the reply.", "If you missed a file, the build prints its name.",
                     "You should have received the drawing. Size the beam.", "What happens when an agent skips a rule of the linter?",
                     "The index already exists, so do not duplicate the key.", "The rules are meant only for steel members. Which clause covers timber?",
                     "How many times do I call the API per minute at this rate?", "You have not given a load yet in the test fixture; the parser must refuse it.",
                     "I have explained the geometry in the file. Compute the mass.", "The test asserts that the wrong result raises an error.",
                     "The word tare is a wrong term for net mass in this standard?", "I asked for a quote at the foundry. Which alloy costs less?",
                     "Your input was incomplete is the text of error 12. Translate it.", "J'ai demandé un devis au fournisseur. Compare les deux prix.",
                     "Quand le capteur donne un mauvais résultat, le relais s'ouvre.", "Si tu as oublié un fichier, le programme le nomme."):
            with self.subTest(text=text):
                self.assertEqual(incidents.signal_matches(text), [])

    def test_two_rules_on_the_same_words_give_one_signal(self):
        self.assertEqual([row["signal"] for row in incidents.signal_matches("You used the wrong drawing.")], ["wrong_result"])

    def test_references_hold_ids_only(self):
        self.assertIsNotNone(incidents.emit(self.store, "use", refs=["rule-1", "kb.fact:2"], input_refs=[]))
        for value in (["/home/user/file"], ["two words"], "rule-1", [3], [""], ["x" * 201]):
            with self.subTest(value=value):
                self.assertIsNone(incidents.emit(self.store, "use", refs=value))

    def test_an_observed_call_keeps_its_reply_its_refusal_and_its_future(self):
        from concurrent.futures import Future

        reply = {"matches": [{"id": "rule-1"}], "total": 1}
        self.assertIs(incidents.observed(self.store, "find_rules", lambda: reply, {"query": "secret"}), reply)
        future = Future()
        self.assertIs(incidents.observed(self.store, "answer_goal", lambda: future), future)
        self.assertEqual(len(incidents.events(self.store)[0]), 1)
        future.set_result({"conclusions": [], "status": "incomplete"})

        def refuse():
            raise ValueError("secret reason")

        with self.assertRaisesRegex(ValueError, "secret reason"):
            incidents.observed(self.store, "get", refuse, {"id": "rule-1"})
        incidents.observed(self.store, "list_kbs", lambda: {})
        # The refusal also gives an observation for the failure list.
        rows = [row for row in incidents.events(self.store)[0] if row["kind"] == "use"]
        self.assertEqual([(row["family"], row["outcome"], row["total"], row["refs"], row["input_refs"]) for row in rows],
                         [("rule", "found", 1, ["rule-1"], []), ("inference", "incomplete", 0, [], []), ("record", "refused", None, [], ["rule-1"])])
        self.assertNotIn("secret", self.log.read_text())

    def test_a_capture_error_and_a_capture_off_change_no_reply(self):
        with patch.object(incidents, "emit", side_effect=RuntimeError("disk")):
            self.assertEqual(incidents.observed(self.store, "get", lambda: 7), 7)
        self.configure(False)
        self.assertEqual(incidents.observed(self.store, "get", lambda: 8), 8)
        self.assertEqual(self.log.read_bytes(), b"")

    def test_signal_rules_keep_offsets_and_ignore_quoted_examples(self):
        prompt = 'You used the wrong drawing. Example: "you are an idiot" I corrected you.'
        matches = incidents.signal_matches(prompt)
        self.assertEqual([row["signal"] for row in matches], ["wrong_result", "correction"])
        for row in matches:
            self.assertEqual(prompt[row["start"]:row["end"]].lower(),
                             "you used the wrong" if row["signal"] == "wrong_result" else "i corrected you")
        self.assertEqual([row["ordinal"] for row in matches], [1, 2])

    def test_real_hook_branch_captures_before_route_and_returns_same_response(self):
        from harness import cli, components, policy
        self.store.snapshot = lambda: {"jobs": {}, "decision_goals": {}}
        event = dict(hook_event_name="UserPromptSubmit", prompt="You used the wrong drawing.",
                     event_id="host-event", session_id="host-session")
        response = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "route"}}
        with patch.object(cli, "read", return_value=event), \
                patch.object(policy, "resolve", return_value={"harness": True}), \
                patch.object(components, "effective", return_value=True), \
                patch.object(Path, "cwd", return_value=self.root), \
                patch.object(cli, "prompt_hook", return_value=response) as route:
            result = cli.invoke(self.store, SimpleNamespace(action="hook"))
        self.assertIs(result, response)
        route.assert_called_once_with(self.store, event)
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        self.assertEqual([row["kind"] for row in rows],
                         ["submission", "interaction.signal", "route"])
        self.assertEqual(rows[0]["source_event_id"], "host-event")
        self.assertEqual(rows[1]["signal"], "wrong_result")
        self.assertEqual(rows[2]["outcome"], "routed")
        self.assertEqual(rows[2]["host_session"], "host-session")


    def test_real_submission_capture_supplies_owned_goal_revision_to_dreamon(self):
        from datetime import datetime
        from harness import cli, components, dreamon_usage, policy
        from harness.state import digest

        self.store.actor = "actor-a"
        job = dict(request_id="request-a", project=self.store.key, session=self.store.session,
                   operation="find", input_digest="input-a", request=dict(input={}))
        active = dict(goal_id="goal-a", revision=3, status="ACTIVE", project=self.store.key,
                      session=self.store.session, actor=self.store.actor,
                      permitted_operations=["find"], request_refs=[dict(
                          request_id="request-a", operation="find", input_digest="input-a",
                          request_digest=digest(job["request"]))])
        state = dict(jobs={"request-a": job}, decision_goals={"goal-a": active})
        self.store.snapshot = lambda: state
        current = dict(request_id="request-a", project=self.store.key, receipt_digest=digest(job))
        event = dict(hook_event_name="UserPromptSubmit", prompt="You used the wrong drawing.",
                     event_id="host-owned-goal", task_context=dict(current_task=current), cwd=str(self.root))
        with patch.object(cli, "read", return_value=event), \
                patch.object(policy, "resolve", return_value={"harness": True}), \
                patch.object(components, "effective", return_value=True), \
                patch.object(cli, "prompt_hook", return_value={}):
            cli.invoke(self.store, SimpleNamespace(action="hook"))
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        self.assertEqual([(row["kind"], row["goal_revision"]) for row in rows],
                         [("submission", 3), ("interaction.signal", 3), ("route", 3)])
        submission_time = datetime.fromisoformat(rows[0]["received_at"]).timestamp()
        proof = dict(checks_expected=1, checks_passed=1, value_checks=1, check_digest="a" * 64)
        active.update(status="COMPLETED", completed=submission_time + 9, owner_instruction_ref="host-owned-goal",
                      completion_checks=[{}], verification=proof)
        self.assertIsNotNone(incidents.emit(self.store, "goal", goal_id="goal-a", goal_revision=3,
                                           request_id="request-a", status="complete", remaining_count=0, **proof))
        records = dreamon_usage.observations(self.store, {"goal_id": "goal-a"})
        outcome = next(row for row in records if row["kind"] == "goal_outcome")
        self.assertEqual(outcome["verified_at"] - outcome["requested_at"], 9)
        self.assertIn(rows[0]["event_id"], outcome["evidence"])

    def test_unowned_goal_and_stale_task_receipt_cannot_bind_submission(self):
        from harness import cli, components, policy
        from harness.state import digest

        self.store.actor = "actor-a"
        job = dict(request_id="request-a", project=self.store.key, session=self.store.session,
                   operation="find", input_digest="input-a", request=dict(input={}))
        active = dict(goal_id="goal-a", revision=3, status="ACTIVE", project=self.store.key,
                      session=self.store.session, actor="another-actor",
                      permitted_operations=["find"], request_refs=[dict(
                          request_id="request-a", operation="find", input_digest="input-a",
                          request_digest=digest(job["request"]))])
        self.store.snapshot = lambda: dict(jobs={"request-a": job}, decision_goals={"goal-a": active})
        for owner, receipt in (("another-actor", digest(job)), ("actor-a", "stale-digest")):
            active["actor"] = owner
            current = dict(request_id="request-a", project=self.store.key, receipt_digest=receipt)
            event = dict(hook_event_name="UserPromptSubmit", prompt="Check the result.",
                         event_id="host-" + owner, task_context=dict(current_task=current), cwd=str(self.root))
            with patch.object(cli, "read", return_value=event), \
                    patch.object(policy, "resolve", return_value={"harness": True}), \
                    patch.object(components, "effective", return_value=True), \
                    patch.object(cli, "prompt_hook", return_value={}):
                cli.invoke(self.store, SimpleNamespace(action="hook"))
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(diagnostics, [])
        self.assertEqual([row.get("goal_revision") for row in rows if row["kind"] == "submission"], [None, None])

    def test_real_store_invoke_retry_dedup_empty_route_and_off(self):
        from harness import cli
        from harness.state import Store
        with patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "state")}):
            store = Store(project=self.root, session="session-a")
            event = dict(hook_event_name="UserPromptSubmit", prompt="neutral engineering request", event_id="same-host-id",
                         session_id="host-session", cwd=str(self.root))
            with patch.object(cli, "read", return_value=event):
                first = cli.invoke(store, SimpleNamespace(action="hook"))
                second = cli.invoke(store, SimpleNamespace(action="hook"))
            self.assertEqual(first, {})
            self.assertEqual(second, {})
            rows, diagnostics = incidents.events(store)
            self.assertEqual(diagnostics, [])
            self.assertEqual([row["kind"] for row in rows], ["submission", "route"])
            changed = dict(event, event_id="different-host-id", prompt="You used the wrong drawing.")
            with patch.object(cli, "read", return_value=changed):
                cli.invoke(store, SimpleNamespace(action="hook"))
            rows, _ = incidents.events(store)
            self.assertEqual(len([row for row in rows if row["kind"] == "submission"]), 2)
            self.assertEqual(len([row for row in rows if row["kind"] == "interaction.signal"]), 1)
            self.configure(False)
            before = self.log.read_bytes()
            with patch.object(cli, "read", return_value=event):
                self.assertEqual(cli.invoke(store, SimpleNamespace(action="hook")), {})
            self.assertEqual(self.log.read_bytes(), before)

    def test_replay_flag_is_not_written(self):
        from harness import cli
        event = dict(hook_event_name="UserPromptSubmit", prompt="wrong drawing", replay=True)
        response = {}
        with patch.object(cli, "read", return_value=event), patch.object(cli, "prompt_hook", return_value=response):
            self.assertIs(cli.invoke(self.store, SimpleNamespace(action="hook")), response)
        self.assertEqual(self.log.read_bytes(), b"")



    def test_interleaved_host_replay_and_new_complaints(self):
        from harness import cli
        from harness.state import Store
        with patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "state")}):
            store = Store(project=self.root, session="session-a")
            for key, prompt in [
                ("a", "The report is unreadable."),
                ("b", "> You missed the price\nYou left out the evidence. You used the wrong drawing."),
                ("a", "The report is unreadable."),
                ("c", "The report is unreadable."),
                ("d", "“You failed” is a quotation. You are an idiot."),
                ("e", "‘You were not authorized’"),
                ("f", "Example: you missed this."),
                ("g", "> useless")]:
                event = dict(hook_event_name="UserPromptSubmit", session_id="run", cwd=str(self.root),
                             prompt=prompt, event_id=key)
                with patch.object(cli, "read", return_value=event):
                    cli.invoke(store, SimpleNamespace(action="hook"))
            rows, diagnostics = incidents.events(store)
        self.assertEqual(diagnostics, [])
        self.assertEqual([(r["source_event_id"], r["signal"]) for r in rows if r["kind"] == "interaction.signal"],
                         [("a", "wrong_result"), ("b", "missing_work"), ("b", "wrong_result"),
                          ("c", "wrong_result"), ("d", "insult")])
        self.assertEqual(sum(r["kind"] == "submission" for r in rows), 7)

    def test_competing_producers_preserve_prior_bytes_and_do_not_read_log(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier = Barrier(2)
        def append(name):
            barrier.wait(timeout=5)
            return incidents.emit(self.store, "operation", request_id=name, status="FAILED")
        self.log.write_bytes(b"Earlier notes")
        with patch.object(incidents, "events", side_effect=AssertionError("append scanned log")), \
                ThreadPoolExecutor(max_workers=2) as pool:
            keys = list(pool.map(append, ["measure", "import"]))
        self.assertTrue(self.log.read_bytes().startswith(b"Earlier notes\n"))
        rows, gaps = incidents.events(self.store)
        self.assertEqual(gaps, [])
        self.assertCountEqual([row["event_id"] for row in rows], keys)
        self.assertCountEqual([row["request_id"] for row in rows], ["measure", "import"])

    def test_partial_frame_followed_by_unrelated_event_then_retry(self):
        write = os.write
        for size in (3, 42, -6):
            with self.subTest(size=size):
                self.log.write_bytes(b"Prior record\n")
                with patch.object(os, "write", side_effect=lambda fd, data: write(fd, data[:size])), \
                        patch("sys.stderr.write") as errors:
                    self.assertIsNone(incidents.emit(self.store, "submission", source_event_id="failed"))
                self.assertTrue(errors.called)
                before = self.log.read_bytes()
                other = incidents.emit(self.store, "operation", request_id="other")
                repaired = incidents.emit(self.store, "submission", source_event_id="failed")
                incidents.emit(self.store, "submission", source_event_id="failed")
                self.assertTrue(self.log.read_bytes().startswith(before))
                rows, gaps = incidents.events(self.store)
                self.assertTrue(gaps)
                self.assertEqual([row["event_id"] for row in rows], [other, repaired])

    def test_invalid_destinations_do_not_redirect_capture(self):
        outside = self.root / "evidence.md"
        outside.touch(mode=0o600)
        (self.root / "_local/linked.md").hardlink_to(outside)
        (self.root / "_local/sub").symlink_to(self.root, target_is_directory=True)
        for path in ("missing.md", "linked.md", "sub/evidence.md"):
            with self.subTest(destination=path), patch("sys.stderr.write") as errors:
                self.configure(True, "_local/" + path)
                self.assertIsNone(incidents.emit(self.store, "operation", request_id="write"))
                self.assertTrue(errors.called)
                self.assertEqual(outside.read_bytes(), b"")
                self.configure(True)
                self.assertIsNotNone(incidents.emit(self.store, "operation", request_id="inspect"))

    def part(self, number, packed=False):
        return self.log.with_name(f"{self.log.name}.{number:06}" + (".gz" if packed else ""))

    def names(self):
        return sorted(path.name for path in self.log.parent.iterdir())

    def test_a_full_event_file_becomes_a_part_and_the_stream_keeps_its_bytes(self):
        with patch.object(incidents, "SPLIT_BYTES", 600):
            sent = [incidents.emit(self.store, "operation", operation=f"step-{index}") for index in range(9)]
        self.assertEqual(self.names(), [self.log.name, self.part(1).name, self.part(2).name, self.log.name + ".lock"])
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)
        raw = incidents.read_capture(self.store)
        self.assertEqual(raw, b"".join(path.read_bytes() for path in (self.part(1), self.part(2), self.log)))
        first, second = (self.part(number).stat().st_size for number in (1, 2))
        self.assertEqual(incidents.compress_parts(self.store, first - 1), [])
        self.assertEqual(incidents.compress_parts(self.store, first), [self.part(1, True).name])
        self.assertTrue(self.part(2).is_file())
        self.assertEqual(incidents.compress_parts(self.store, first + second), [self.part(2, True).name])
        self.assertFalse(self.part(1).exists() or self.part(2).exists())
        self.assertEqual(incidents.read_capture(self.store), raw)
        rows, diagnostics = incidents.events(self.store)
        self.assertEqual(([row["event_id"] for row in rows], diagnostics), (sent, []))
        self.assertEqual(incidents.compress_parts(self.store, len(raw)), [])

    def test_a_split_that_stopped_ends_at_the_next_event(self):
        kept = incidents.emit(self.store, "operation", operation="first")
        rename, calls = os.rename, []

        def stop(*arguments, **options):
            calls.append(arguments)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return rename(*arguments, **options)

        with patch.object(incidents, "SPLIT_BYTES", 10), patch.object(incidents.os, "rename", side_effect=stop), \
                self.assertRaises(KeyboardInterrupt):
            incidents.emit(self.store, "operation", operation="second")
        self.assertFalse(self.log.exists())
        later = incidents.emit(self.store, "operation", operation="third")
        self.assertEqual([row["event_id"] for row in incidents.events(self.store)[0]], [kept, later])
        self.assertNotIn(self.log.name + ".new", self.names())

    def test_a_reader_delays_the_split_and_loses_no_event(self):
        first = incidents.emit(self.store, "operation", operation="first")
        with incidents._event_folder(self.root, "_local/incidents.md", write=False) as (_, _, lock), \
                patch.object(incidents, "SPLIT_BYTES", 10):
            incidents.fcntl.flock(lock, incidents.fcntl.LOCK_SH)
            second = incidents.emit(self.store, "operation", operation="second")
            self.assertFalse(self.part(1).exists())
        with patch.object(incidents, "SPLIT_BYTES", 10):
            third = incidents.emit(self.store, "operation", operation="third")
        self.assertTrue(self.part(1).is_file())
        self.assertEqual([row["event_id"] for row in incidents.events(self.store)[0]], [first, second, third])

    def test_a_damaged_or_absent_part_gives_a_diagnostic_and_the_writer_continues(self):
        with patch.object(incidents, "SPLIT_BYTES", 10):
            for name in "abc":
                incidents.emit(self.store, "operation", operation=name)
        incidents.compress_parts(self.store, 10 ** 9)
        packed = self.part(1, True)
        whole = packed.read_bytes()
        packed.write_bytes(whole[:-12])
        self.assertIn("damaged part", incidents.events(self.store)[1][0])
        self.assertIsNotNone(incidents.emit(self.store, "operation", operation="d"))
        packed.unlink()
        self.assertIn("is absent", incidents.events(self.store)[1][0])
        packed.write_bytes(whole)
        packed.chmod(0o600)
        self.assertEqual(len(incidents.events(self.store)[0]), 4)


if __name__ == "__main__":
    unittest.main()
