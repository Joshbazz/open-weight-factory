"""pod/serve-vllm.sh names no model: it starts vLLM with the facts the laptop sends for the session's model.

The reference is what real sessions recorded. Until 2026-12-04 the script had one branch for Qwen 3.8 and one for
Inkling 2 Mini; each line below is the command line a paid session started its server with, from that session's
record of the pod (runs/records/<session>/pod/pod-info.txt, "server_args"). The script is run here with
LAB_DRY_RUN=1, which prints the command and starts nothing, and must print those lines to the letter.
Qwen4 has no session yet: its line is held to vLLM's own recipe for it.
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from openfactory.adapters.outbound.models_folder import model_named, pod_file
from tests.support import HARNESS

POD = HARNESS / "pod"
COMMON = ("--host 127.0.0.1 --port {port} --max-model-len 262144 {cache}--gpu-memory-utilization 0.92 --max-num-seqs {slots} "
          "--enable-prefix-caching ")
QWEN = ("vllm serve /root/model-fp8 --served-model-name qwen3.8-27b " + COMMON
        + "--reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder "
        "--default-chat-template-kwargs {{\"reasoning_effort\": \"medium\"}} --chat-template /root/kit/vllm-chat-template.jinja "
        "{text_only}--speculative-config.method mtp --speculative-config.num_speculative_tokens 3")
INKLING = ("vllm serve /root/inkling --served-model-name qwen3.8-27b inkling-2-mini " + COMMON
           + "--reasoning-parser inkling --enable-auto-tool-choice --tool-call-parser inkling "
           "--default-chat-template-kwargs {{\"reasoning_effort\": \"medium\"}} "
           "--speculative-config {{\"method\":\"dspark\",\"num_speculative_tokens\":7,\"draft_sample_method\":\"probabilistic\"}}")
KV_FP8 = "--kv-cache-dtype fp8 "


def dry_run(model: str, slots: int = 8, **settings) -> list[str]:
    """What serve-vllm.sh would start for that model with a version's pod settings. -> the lines it prints."""
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "model.env"
        file.write_text(pod_file(model_named(model), "vllm", settings))
        env = {"PATH": os.environ["PATH"], "KIT": str(POD), "LAB_MODEL_FILE": str(file), "LAB_DRY_RUN": "1", **settings}
        ran = subprocess.run(["bash", str(POD / "serve-vllm.sh"), str(slots), "262144"], capture_output=True, text=True, env=env)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.replace(str(POD), "/root/kit").splitlines()


class TheCommandLinesPaidSessionsRecorded(unittest.TestCase):
    def test_qwen_3_8_as_s45_and_s46_started_it(self):
        said = dry_run("qwen3.8-27b", LAB_MTP="1", LAB_VLLM_EFFORT="medium")
        self.assertEqual(said[0], QWEN.format(port=9931, slots=8, cache=KV_FP8, text_only=""))

    def test_qwen_3_8_text_only_as_s47_started_it(self):
        said = dry_run("qwen3.8-27b", LAB_MTP="1", LAB_VLLM_EFFORT="medium", LAB_VLLM_TEXT_ONLY="1")
        self.assertEqual(said[0], QWEN.format(port=9931, slots=8, cache=KV_FP8, text_only="--language-model-only "))

    def test_qwen_3_8_behind_the_stream_tap_with_twelve_slots_as_s49_started_it(self):
        said = dry_run("qwen3.8-27b", slots=12, LAB_MTP="1", LAB_VLLM_EFFORT="medium", LAB_VLLM_TEXT_ONLY="1", LAB_STREAM_TAP="1")
        self.assertEqual(said[0], QWEN.format(port=9930, slots=12, cache=KV_FP8, text_only="--language-model-only "))

    def test_inkling_2_mini_as_s34_and_s35_started_it_under_the_name_old_versions_gave_it(self):
        said = dry_run("inkling", LAB_MTP="1", LAB_VLLM_EFFORT="medium")
        self.assertEqual(said[0], INKLING.format(port=9931, slots=8, cache=""))


class WhatEveryModelIsServedWith(unittest.TestCase):
    def test_without_drafting_the_models_drafting_is_left_out_and_nothing_else_changes(self):
        with_it, without = dry_run("qwen3.8-27b", LAB_MTP="1"), dry_run("qwen3.8-27b")
        drafting = "--speculative-config.method mtp --speculative-config.num_speculative_tokens 3"
        self.assertEqual(without, [with_it[0].replace(drafting, "")], "the line ends in a space, as it always has")
        self.assertEqual(with_it[1], "drafting on: --speculative-config.method mtp --speculative-config.num_speculative_tokens 3")

    def test_a_drafting_method_of_the_versions_own_takes_the_place_of_the_models(self):
        said = dry_run("qwen3.8-27b", LAB_MTP="1", LAB_SPEC_JSON='{"method":"ngram"}')
        self.assertTrue(said[0].endswith(' --speculative-config {"method":"ngram"}'))
        self.assertNotIn("mtp", said[0])

    def test_thinking_off_and_the_checkpoints_own_template(self):
        said = dry_run("qwen3.8-27b", LAB_VLLM_THINKING="off", LAB_VLLM_TEMPLATE="model")[0]
        self.assertIn('--default-chat-template-kwargs {"enable_thinking": false}', said)
        self.assertNotIn("--chat-template ", said)

    def test_it_stops_with_one_line_when_the_laptop_sent_no_model(self):
        env = {"PATH": os.environ["PATH"], "KIT": str(POD), "LAB_MODEL_FILE": "/nowhere/model.env", "LAB_DRY_RUN": "1"}
        ran = subprocess.run(["bash", str(POD / "serve-vllm.sh")], capture_output=True, text=True, env=env)
        self.assertEqual(ran.returncode, 1)
        self.assertIn("!! no model file at /nowhere/model.env: the pod names no model of its own", ran.stdout)


class Qwen4AsItsRecipeServesIt(unittest.TestCase):
    """recipes.vllm.ai/Qwen/Qwen4-35B-A3B for one RTX Pro 6000, text only, read 2026-12-04. The recipe leaves the
    context to vLLM (--max-model-len auto); the lab pins it, as for every model. Not yet run on a pod."""

    RECIPE = ["--trust-remote-code", "--enable-prefix-caching", "--disable-flashinfer-autotune", "--kv-cache-dtype nvfp4",
              "--attention-config.indexer_kv_dtype fp8", "--enable-auto-tool-choice", "--tool-call-parser qwen4",
              "--reasoning-parser qwen4", "--language-model-only",
              '--speculative-config {"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}']

    def test_every_flag_of_the_recipe_is_on_its_command_line(self):
        said = dry_run("qwen4-35b-a3b", LAB_MTP="1", LAB_VLLM_EFFORT="high", LAB_VLLM_TEXT_ONLY="1")[0]
        for flag in self.RECIPE:
            self.assertIn(f" {flag}", said)
        self.assertTrue(said.startswith("vllm serve /root/model-qwen4-35b-a3b --served-model-name qwen3.8-27b qwen4-35b-a3b "))
        self.assertIn('--default-chat-template-kwargs {"reasoning_effort": "high"}', said)
        self.assertNotIn("--chat-template ", said, "its tokenizer is the checkpoint's own code; the lab has no template for it")
