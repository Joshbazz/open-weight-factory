"""The models in harness/models/, and what the pod is told about each."""
import json
import re
import shlex
import unittest

from openfactory import bootstrap
from openfactory.adapters.outbound.engines import ENGINES, engine_of
from openfactory.adapters.outbound.models_folder import MODELS, every_model, model_named, model_of, pod_file
from openfactory.domain.records import SERVED_AS
from tests.support import HARNESS

POD = HARNESS / "pod"
# The scripts that read a model's facts, by the engine they serve with. session-up.sh reads the same file: its own
# few facts are checked with llama's, the one engine it still sets up itself.
READ_BY = {"vllm": ("model.sh", "install-vllm.sh", "serve-vllm.sh"),
           "llama": ("model.sh", "serve.sh", "session-up.sh"),
           "sglang": ("model.sh", "serve-sglang.sh")}
# Facts session-up.sh reads with a default, because a pod of another engine has them too or not at all.
WITH_A_DEFAULT = {"MODEL_DIR"}
A_FACT = re.compile(r"(?<![A-Z_])MODEL_[A-Z0-9_]+")


def facts_told(model, engine: str, pod_env=None) -> dict:
    """The pod's model file, read back as a shell would: name -> the text after the `=`."""
    lines = pod_file(model, engine, pod_env or {}).splitlines()
    return dict(line.split("=", 1) for line in lines if not line.startswith("#"))


class TheModelsThereAre(unittest.TestCase):
    def test_every_file_loads_under_its_own_name_and_by_the_names_old_versions_used(self):
        models = every_model()
        self.assertEqual(sorted(models), ["inkling-2-mini", "qwen3.8-27b", "qwen4-35b-a3b"])
        for name, model in models.items():
            self.assertEqual((model.name, model_named(name)), (name, model))
        self.assertEqual(model_named("inkling").name, "inkling-2-mini", "inkling-2-mini.v1 says LAB_MODEL=inkling")
        self.assertEqual(model_of({}).name, SERVED_AS, "a version that names none is from before there was a second")
        with self.assertRaisesRegex(ValueError, "no model called 'gpt-oss': this harness knows inkling-2-mini, qwen3.8-27b, "
                                                "qwen4-35b-a3b"):
            model_named("gpt-oss")

    def test_every_harness_version_names_a_model_its_engine_can_serve_with_settings_the_model_takes(self):
        versions = sorted((HARNESS / "versions").glob("*.json"))
        self.assertGreater(len(versions), 10)
        for file in versions:
            version = json.loads(file.read_text())
            with self.subTest(version=file.name):
                model, told = bootstrap.model_on_pod(version)
                self.assertTrue(file.name.startswith(model.name + ".v"), "a version file is named for its model")
                self.assertIn(f"MODEL_ENGINE={engine_of(version).name}", told)

    def test_every_fact_a_pod_script_reads_is_in_every_model_that_engine_serves(self):
        """A model file that leaves a fact out fails here, on the laptop, and not as an unset variable on a pod."""
        self.assertEqual(sorted(READ_BY), sorted(ENGINES))
        for engine, scripts in READ_BY.items():
            read = set()
            for script in scripts:
                read |= set(A_FACT.findall((POD / script).read_text()))
            self.assertGreater(len(read), 4, engine)
            serving = [model for model in every_model().values() if engine in model.serving]
            self.assertGreater(len(serving), 0, f"no model can be served with {engine}")
            for model in serving:
                with self.subTest(engine=engine, model=model.name):
                    self.assertEqual(sorted(read - set(facts_told(model, engine)) - WITH_A_DEFAULT), [])

    def test_a_model_is_refused_for_an_engine_it_has_no_facts_for(self):
        with self.assertRaisesRegex(ValueError, "qwen4-35b-a3b has no facts for the engine llama: its file names vllm"):
            pod_file(model_named("qwen4-35b-a3b"), "llama", {})


class WhatThePodIsTold(unittest.TestCase):
    def test_the_first_name_served_is_the_one_every_packet_asks_for_and_the_second_is_the_models_own(self):
        self.assertEqual(facts_told(model_named("qwen3.8-27b"), "vllm")["MODEL_SERVED_AS"], "(qwen3.8-27b)")
        self.assertEqual(facts_told(model_named("qwen4-35b-a3b"), "vllm")["MODEL_SERVED_AS"], "(qwen3.8-27b qwen4-35b-a3b)")

    def test_a_list_is_a_shell_array_and_every_item_survives_the_shell(self):
        told = facts_told(model_named("qwen4-35b-a3b"), "vllm")
        self.assertEqual(shlex.split(told["MODEL_DRAFT_ARGS"].strip("()")),
                         ["--speculative-config", '{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'])
        self.assertEqual(told["MODEL_ALSO_INSTALL"], "(tiktoken)")
        self.assertEqual(told["MODEL_TEMPLATE"], "''", "no template of the lab's own: the checkpoint's is used")
        self.assertEqual(told["MODEL_DRAFT_MAY_BE_REFUSED"], "0")

    def test_how_many_tokens_are_drafted_is_the_versions_setting_or_the_models_own_number(self):
        qwen = model_named("qwen3.8-27b")
        self.assertTrue(facts_told(qwen, "vllm")["MODEL_DRAFT_ARGS"].endswith("num_speculative_tokens 3)"))
        self.assertTrue(facts_told(qwen, "vllm", {"LAB_MTP_N": "5"})["MODEL_DRAFT_ARGS"].endswith("num_speculative_tokens 5)"))


class WhatAModelRefuses(unittest.TestCase):
    def test_an_effort_it_does_not_have_is_refused_before_a_pod_is_rented(self):
        qwen4 = model_named("qwen4-35b-a3b")
        self.assertEqual(qwen4.refuses("medium"), "qwen4-35b-a3b has no reasoning effort 'medium': it takes xhigh, high, low")
        self.assertEqual((qwen4.refuses("high"), qwen4.refuses("")), ("", ""))
        self.assertEqual(model_named("qwen3.8-27b").refuses("medium"), "")
        v7 = json.loads((HARNESS / "versions" / "qwen3.8-27b.v7.json").read_text())
        with self.assertRaisesRegex(ValueError, "no reasoning effort 'medium'"):
            bootstrap.model_on_pod({**v7, "pod_env": {**v7["pod_env"], "LAB_MODEL": "qwen4-35b-a3b"}})

    def test_the_effort_a_claude_session_is_given_is_one_the_model_takes(self):
        for model in every_model().values():
            self.assertIn(model.claude_effort, model.efforts, model.name)


class TheModelsFolder(unittest.TestCase):
    def test_it_is_beside_the_versions_and_the_machines(self):
        self.assertEqual(MODELS, HARNESS / "models")
