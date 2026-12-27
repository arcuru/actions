"""Check defining-repository action inputs that actionlint cannot resolve."""

from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAMES = ("action.yml", "action.yaml")


def load_yaml(path):
    # Keep YAML names like `on` as strings, not YAML 1.1 booleans.
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def step_groups():
    workflows = ROOT / ".github/workflows"
    for path in sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")]):
        for job, spec in load_yaml(path)["jobs"].items():
            yield path, job, spec.get("steps", [])

    for name in MANIFEST_NAMES:
        for path in sorted((ROOT / ".github/actions").rglob(name)):
            runs = load_yaml(path)["runs"]
            if runs["using"] == "composite":
                yield path, "runs", runs["steps"]


class SelfActionInputs(unittest.TestCase):
    def test_self_action_inputs_match_manifests(self):
        for caller, group, steps in step_groups():
            for index, step in enumerate(steps, start=1):
                uses = step.get("uses", "")
                if not uses.startswith("$/"):
                    continue

                location = f"{caller.relative_to(ROOT)}:{group}:step {index}"
                with self.subTest(caller=location, target=uses):
                    target = (ROOT / uses[2:]).resolve()
                    self.assertTrue(
                        target.is_relative_to(ROOT), "Target leaves the defining repository"
                    )
                    manifest = next(
                        (target / name for name in MANIFEST_NAMES if (target / name).is_file()),
                        None,
                    )
                    self.assertIsNotNone(manifest, "Target has no action.yml or action.yaml")

                    inputs = load_yaml(manifest).get("inputs", {})
                    supplied = set(step.get("with", {}))
                    required = {
                        key for key, spec in inputs.items()
                        if spec.get("required", "false").lower() == "true"
                        and "default" not in spec
                    }
                    unknown = sorted(supplied - inputs.keys())
                    missing = sorted(required - supplied)
                    self.assertFalse(unknown, f"Unknown inputs: {unknown}")
                    self.assertFalse(missing, f"Missing required inputs: {missing}")
