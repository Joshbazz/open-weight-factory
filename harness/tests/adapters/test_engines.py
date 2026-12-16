"""The inference engines the harness knows, and what it collects from the pod for each."""
import json
import unittest

from openfactory.adapters.outbound.engines import ENGINES, LLAMA_CPP, SGLANG, VLLM, engine_named, engine_of
from openfactory.adapters.outbound.evidence_folder import pod_info_command
from tests.support import HARNESS


class TheEnginesThereAre(unittest.TestCase):
    def test_each_has_a_start_script_in_the_kit_and_its_own_files(self):
        scripts = {"vllm": "serve-vllm.sh", "sglang": "serve-sglang.sh", "llama": "serve.sh"}
        self.assertEqual(sorted(ENGINES), sorted(scripts))
        for name, script in scripts.items():
            engine = engine_named(name)
            source = (HARNESS / "pod" / script).read_text()
            with self.subTest(engine=name):
                self.assertIn(engine.args_file, source, "the start script writes the args file the harness reads")
                self.assertIn(engine.log, source, "and the log the harness collects")
                self.assertIn("127.0.0.1", source)
                self.assertIn("9931", source)
                self.assertIn("/health", source)

    def test_every_harness_version_names_an_engine_this_harness_knows(self):
        versions = sorted((HARNESS / "versions").glob("*.json"))
        self.assertGreater(len(versions), 0)
        for file in versions:
            self.assertEqual(engine_of(json.loads(file.read_text())), VLLM, file.name)

    def test_a_version_that_names_none_gets_the_pods_own_default_and_an_unknown_one_is_refused(self):
        self.assertEqual(engine_of({}), LLAMA_CPP)
        self.assertEqual(engine_of({"pod_env": {"LAB_SERVER": "sglang"}}), SGLANG)
        with self.assertRaisesRegex(ValueError, "no inference engine called 'tgi': this harness knows llama, sglang, vllm"):
            engine_named("tgi")


class WhatIsCollectedFromThePod(unittest.TestCase):
    def test_the_engines_own_log_versions_and_install_log_are_in_the_bundle(self):
        vllm, sglang = pod_info_command(VLLM), pod_info_command(SGLANG)
        self.assertIn("/root/vllm/bin/pip freeze", vllm)
        self.assertTrue(vllm.endswith("gzip -kf /root/vllm.log; tar czf /root/s-pod.tgz metrics vllm.log.gz session-up.log watchdog.log "
                                      "pod-info.txt vllm-install.log 2>/dev/null; ls -la /root/s-pod.tgz"))
        self.assertIn("/root/sgl/bin/pip freeze", sglang)
        self.assertTrue(sglang.endswith("gzip -kf /root/sglang.log; tar czf /root/s-pod.tgz metrics sglang.log.gz session-up.log "
                                        "watchdog.log pod-info.txt 2>/dev/null; ls -la /root/s-pod.tgz"))
        self.assertNotIn("vllm", sglang)
