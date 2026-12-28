"""Owner-local cached classifier identity and isolation."""

from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness import local_models
from installers.multiclient.adapter.bind_runtime import code_digests


class ProjectClassifier(unittest.TestCase):
    def test_ready_only_mismatched_service_gets_status_without_classification(self):
        with patch.object(local_models, "settings", return_value={"classifier": True}), \
                patch.object(local_models, "socket_path", return_value=Path("/tmp/fixture.sock")), \
                patch.object(local_models, "exchange", return_value={"state": "running", "same_code": False}) as exchange, \
                patch.object(local_models, "start", side_effect=AssertionError("lookup cannot start a service")):
            self.assertIsNone(local_models.classify_loaded("Check the fixture."))
        self.assertEqual([call.args[1]["operation"] for call in exchange.call_args_list], ["status"])

    def test_compatible_ready_only_request_keeps_one_loaded_classification(self):
        with patch.object(local_models, "settings", return_value={"classifier": True}), \
                patch.object(local_models, "socket_path", return_value=Path("/tmp/fixture.sock")), \
                patch.object(local_models, "exchange", side_effect=[
                    {"state": "running", "same_code": True}, {"state": "ready", "discipline": "mechanical"},
                ]) as exchange:
            self.assertEqual(local_models.classify_loaded("Check the bearing.")["discipline"], "mechanical")
        self.assertEqual([call.args[1]["operation"] for call in exchange.call_args_list], ["status", "classify_loaded"])

    def test_verified_project_uses_a_different_classifier_socket_without_moving_vectors(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            project = folder / "plant"
            root = project / ".engineering-skills/runtime/fixture"
            (root / "kb").mkdir(parents=True)
            (root / "harness").mkdir()
            files = ("harness/local_models.py", "kb/model_worker.py", *local_models.CLASSIFIER_FILES)
            for name in files:
                (root / name).write_bytes(name.encode())
            known = code_digests(root, files)
            self.assertEqual(set(known), set(files))
            binding = project / ".engineering-skills/binding.json"
            binding.write_text(json.dumps(dict(scope="project", code_binding_version=1,
                               runtime_path=str(root.relative_to(project)), code_sha256=known)))
            with patch.object(local_models, "socket_folder", return_value=folder), \
                    patch.object(local_models, "environment", return_value="default-cache"), \
                    patch.object(local_models, "ROOT", root):
                scoped = local_models.socket_path("classifier")
                vectors = local_models.socket_path("vectors")
                (root / "kb/model_worker.py").write_text("different")
                unbound = local_models.socket_path("classifier")
                self.assertNotEqual(scoped, unbound)
                self.assertEqual(vectors, local_models.socket_path("vectors"))

    def test_cache_identity_requires_both_model_parts_and_never_uses_training_loader(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            root = folder / "package"
            (root / "kb").mkdir(parents=True)
            (root / "kb/request_model.py").write_bytes(b"fixture loader")
            (root / "kb/request-examples.jsonl").write_bytes(b"fixture examples")
            key = sha256(b"fixture examplesfixture loader3.8.21").hexdigest()[:16]
            target = folder / "models" / ("request-" + key)
            (target / "roles").mkdir(parents=True)
            with patch.object(local_models, "ROOT", root), patch.object(local_models, "cache_folder", return_value=folder), \
                    patch("importlib.metadata.version", return_value="3.8.21"):
                with self.assertRaisesRegex(ValueError, "matching owner-local"):
                    local_models.cached_classifier_directory()
                (target / "kinds").mkdir()
                self.assertEqual(local_models.cached_classifier_directory(), target)
                with patch.object(local_models, "bound_classifier_identity", return_value="project"), \
                        patch.object(local_models, "settings", return_value={"classifier": True}), \
                        patch.object(local_models, "exchange", return_value={
                            "state": "ready", "cache_identity": target.name,
                        }) as request:
                    self.assertEqual(local_models.warm_cached_classifier()["cache_identity"], target.name)
                self.assertEqual(request.call_args.args[1]["operation"], "warm_cached_classifier")
