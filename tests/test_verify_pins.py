"""Offline verifier regressions: uv run tests/test_verify_pins.py."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TAG_OBJECT = "d12445ae70c52b1ead8b8a0ac6635f0432af5c80"
COMMIT = "3bdaa03e1ba6bf59a65f84a751d943d549a54e79"
OTHER = "a" * 40
REPO = "snapcore/action-build"


class VerifyPins(unittest.TestCase):
    def verify(self, pin, *, annotated=True, target=COMMIT, tag_object=TAG_OBJECT,
               tag="v1.3.0", peel_error=None, ref_error=None):
        with tempfile.TemporaryDirectory(prefix="verify-pins-") as temp:
            root = Path(temp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            ref_path = f"repos/{REPO}/git/ref/tags/{tag}"
            peel_path = f"repos/{REPO}/git/tags/{tag_object}"
            advisory_path = f"advisories?ecosystem=actions&per_page=100&affects={REPO}"
            if tag == "v1.3.0":
                advisory_path += f"@{tag}"
            routes = {
                f"repos/{REPO}/contents/action.yml?ref={pin}": {},
                ref_path: {"object": {"type": "tag" if annotated else "commit",
                                      "sha": tag_object if annotated else target}},
                peel_path: {"object": {"type": "commit", "sha": target}},
                advisory_path: [],
            }
            if peel_error:
                routes[peel_path] = peel_error
            if ref_error:
                routes[ref_path] = ref_error
            (root / "routes.json").write_text(json.dumps(routes))
            stub = bin_dir / "gh"
            stub.write_text(f"#!{sys.executable}\n" + '''
import json, os, pathlib, sys
root = pathlib.Path(os.environ["TEST_ROOT"])
with (root / "calls").open("a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
routes = json.loads((root / "routes.json").read_text())
if len(sys.argv) != 3 or sys.argv[1] != "api" or sys.argv[2] not in routes:
    print("Unexpected gh invocation", file=sys.stderr)
    sys.exit(99)
response = routes[sys.argv[2]]
if isinstance(response, str):
    print(response, file=sys.stderr)
    sys.exit(1)
print(json.dumps(response))
''')
            stub.chmod(0o755)
            pins = [{"owner": "snapcore", "repo": "action-build", "subpath": "",
                     "ref": pin, "tag": tag, "ref_kind": "sha",
                     "class": "immutable" if tag == "v1.3.0" else "mutable",
                     "file": ".github/workflows/publish.yml"}]
            result = subprocess.run(
                ["bash", str(ROOT / ".github/actions/verify-pins/verify.sh")],
                input=json.dumps(pins), text=True, capture_output=True, timeout=15,
                env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
                     "TEST_ROOT": temp, "RUNNER_TEMP": temp,
                     "GITHUB_OUTPUT": str(root / "output"),
                     "GITHUB_REPOSITORY": "", "HEAD_REF": "", "GITHUB_SHA": ""},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = [json.loads(line) for line in (root / "calls").read_text().splitlines()]
            expected = [["api", f"repos/{REPO}/contents/action.yml?ref={pin}"],
                        ["api", ref_path]]
            if annotated and not ref_error:
                expected.append(["api", peel_path])
            expected.append(["api", advisory_path])
            self.assertEqual(calls, expected)
            output = (root / "output").read_text().split("report<<", 1)[0]
            return dict(line.split("=", 1) for line in output.splitlines()), result.stdout

    def test_annotated_tag_object_and_commit_pins_are_equivalent(self):
        for sha in (TAG_OBJECT, COMMIT):
            for pin in (sha, sha[:9], sha.upper()):
                with self.subTest(pin=pin):
                    output, report = self.verify(pin)
                    self.assertEqual(output["status"], "ok", report)
                    self.assertEqual(output["critical"], "0")
                    self.assertEqual(output["checked"], "1")

    def test_repointed_annotated_tag_rejects_old_object_and_commit(self):
        # The old object is not the object currently named by the version comment.
        for pin in (TAG_OBJECT, COMMIT):
            with self.subTest(pin=pin):
                output, report = self.verify(pin, tag_object=OTHER, target="b" * 40)
                self.assertEqual(output["status"], "critical", report)
                self.assertEqual(output["critical"], "1")
                self.assertIn("was re-pointed upstream", report)

    def test_lightweight_tag_match_and_mismatch(self):
        for pin, expected in ((COMMIT, "ok"), (OTHER, "critical")):
            with self.subTest(pin=pin):
                output, report = self.verify(pin, annotated=False)
                self.assertEqual(output["status"], expected, report)

    def test_matching_object_is_not_accepted_when_peeling_fails(self):
        for error, expected in (("HTTP 404 Not Found", "critical"),
                                ("HTTP 503 Service Unavailable", "warning")):
            with self.subTest(error=error):
                output, report = self.verify(TAG_OBJECT, peel_error=error)
                self.assertEqual(output["status"], expected, report)

    def test_missing_or_unavailable_tag_is_not_a_match(self):
        for error, expected in (("HTTP 404 Not Found", "critical"),
                                ("HTTP 429 rate limited", "warning")):
            with self.subTest(error=error):
                output, report = self.verify(TAG_OBJECT, ref_error=error)
                self.assertEqual(output["status"], expected, report)

    def test_floating_tag_drift_remains_informational(self):
        output, report = self.verify(OTHER, tag="v1")
        self.assertEqual(output["status"], "ok", report)
        self.assertEqual(output["info"], "1")
        self.assertIn("drifted", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
