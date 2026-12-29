"""Run with the Autoware Index scripts in index/scripts or ../autoware-index/scripts."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".github/actions/checkout-index-dependencies"))
import checkout  # noqa: E402


class IndexDependenciesTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "caller"
        subprocess.run(["git", "init", "-q", str(self.source)], check=True)
        scripts = ROOT / "index/scripts"
        if not scripts.exists():
            scripts = ROOT.parent / "autoware-index/scripts"
        (self.root / "scripts").symlink_to(scripts)
        (self.root / "distributions").mkdir()
        self.repos = {}

    def package(self, name: str, deps: str) -> None:
        path = self.source / name / "package.xml"
        path.parent.mkdir()
        path.write_text(f'<package format="3"><name>{name}</name>{deps}</package>')
        subprocess.run(["git", "add", str(path)], cwd=self.source, check=True)

    def register(self, name: str, packages: dict) -> None:
        self.repos[name] = {
            "url": f"https://github.com/example/{name}.git",
            "ref": {"kind": "branch", "value": "main"},
            "packages": packages,
        }

    def resolve(self, distro: str = "jazzy") -> list[str]:
        doc = {"schema_version": "4", "ros_distro": "jazzy", "repositories": self.repos}
        (self.root / "distributions/jazzy.yaml").write_text(json.dumps(doc))
        result = checkout.resolve(self.root, self.source, distro, "https://github.com/example/caller")
        return [item["repo_name"] for item in result]

    def test_unregistered_caller_and_transitive_dependencies(self):
        self.package("detector", "<depend>vendor</depend><test_depend>helper</test_depend>")
        self.register("tools", {"vendor": {"index_dependencies": ["cuda"]}, "helper": {}})
        self.register("runtime", {"cuda": {}})
        self.assertEqual(self.resolve(), ["runtime", "tools"])

    def test_local_packages_override_the_registry(self):
        self.package("detector", "<depend>helper</depend>")
        self.package("helper", "<depend>rclcpp</depend>")
        self.register("upstream", {"detector": {"index_dependencies": ["old"]}, "helper": {}})
        self.register("other", {"old": {}})
        self.assertEqual(self.resolve(), [])

    def test_no_index_dependencies(self):
        self.package("detector", """<depend condition="$ROS_DISTRO == 'humble'">vendor</depend>""")
        self.register("tools", {"vendor": {}})
        self.assertEqual(self.resolve(), [])
        self.assertEqual(self.resolve("humble"), [])

    def test_pinned_commit_replaces_branch(self):
        dep = {
            "repo_name": "vendor",
            "repository": "https://github.com/example/vendor",
            "ref_kind": "branch",
            "ref_value": "main",
        }
        sha = "a" * 40
        with patch("checkout.subprocess.run") as run, patch("checkout.subprocess.check_output", return_value=sha):
            pinned = checkout.checkout(self.root / "resolve", dep)
            self.assertEqual(run.call_args_list[1].args[0][-1], "refs/heads/main")
            run.reset_mock()
            checkout.checkout(self.root / "build", pinned)
            self.assertEqual(run.call_args_list[1].args[0][-1], sha)
