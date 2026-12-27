"""Offline regression for the setup-nix cache inputs and installer config."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import yaml


ACTION = Path(__file__).resolve().parents[1] / ".github/actions/setup-nix/action.yml"
SETTINGS = ("extra-substituters", "extra-trusted-public-keys")
URLS = ("https://one.invalid", "https://two.invalid")
KEYS = tuple(f"{name}-1:{'A' * 43}=" for name in ("one.invalid", "two.invalid"))


class SetupNix(unittest.TestCase):
    def extra_conf(self, steps, inputs, root):
        values = {f"inputs.{name}": value for name, value in inputs.items()}
        install = next(step for step in steps if step["name"] == "Install Nix")
        step = next((s for s in steps[:steps.index(install)] if s.get("id") == "cache-config"), None)
        if step is not None:
            self.assertEqual(step["shell"], "bash")
            self.assertNotIn("${{", step["run"])
            output = root / "output"
            env = {**os.environ, "GITHUB_OUTPUT": str(output)}
            for key, expr in step["env"].items():
                binding = re.fullmatch(r"\$\{\{\s*(inputs\.[\w-]+)\s*\}\}", expr)
                self.assertIsNotNone(binding, expr)
                env[key] = values[binding[1]]
            result = subprocess.run(
                ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
                env=env, cwd=root, text=True, capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for line in output.read_text().splitlines():
                key, sep, value = line.partition("=")
                self.assertEqual(sep, "=", f"Expected a single-line output: {line!r}")
                values[f"steps.{step['id']}.outputs.{key}"] = value

        # Evaluate only the optional cache-setting format used by this action.
        def render(match):
            ref, setting = match.groups()
            value = values[ref]
            return f"{setting} = {value}" if value else ""

        config = re.sub(
            r"\$\{\{\s*([\w.-]+) && format\('(extra-[\w-]+) = \{0\}', \1\) \|\| ''\s*\}\}",
            render, install["with"]["extra-conf"],
        )
        self.assertNotIn("${{", config)
        return config

    def test_limits_each_cache_setting_to_one_line(self):
        action = yaml.load(ACTION.read_text(), Loader=yaml.BaseLoader)
        defaults = tuple(action["inputs"][name]["default"] for name in SETTINGS)
        for name, pair, expected in (
            ("defaults", defaults, ((), ())),
            ("single", (URLS[0], KEYS[0]), (URLS[:1], KEYS[:1])),
            ("spaces", (" ".join(URLS), " ".join(KEYS)), (URLS, KEYS)),
            ("newline URLs", ("\n".join(URLS), KEYS[0]), (URLS, KEYS[:1])),
            ("newline keys", (URLS[0], "\n".join(KEYS)), (URLS[:1], KEYS)),
            ("CRLF", ("\r\n".join(URLS), "\r\n".join(KEYS)), (URLS, KEYS)),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory(prefix="setup-nix-") as temp:
                config = self.extra_conf(action["runs"]["steps"], dict(zip(SETTINGS, pair)), Path(temp))
                result = subprocess.run(
                    ["nix", "--offline", "--extra-experimental-features", "nix-command flakes",
                     "config", "show", "--json"],
                    env={**os.environ, "NIX_CONF_DIR": temp, "NIX_USER_CONF_FILES": "/dev/null",
                         "NIX_CONFIG": "substituters =\ntrusted-public-keys =\n" + config},
                    text=True, capture_output=True, timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                parsed = json.loads(result.stdout)
                for setting, wanted in zip(SETTINGS, expected):
                    self.assertEqual(parsed[setting.removeprefix("extra-")]["value"], list(wanted))
                expected_lines = [["accept-flake-config", "=", "true"]]
                expected_lines.extend([setting, "=", *wanted]
                                      for setting, wanted in zip(SETTINGS, expected) if wanted)
                self.assertEqual([line.split() for line in config.splitlines() if line.strip()],
                                 expected_lines)
