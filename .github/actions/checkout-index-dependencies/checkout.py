"""Check out the same Index sources for image selection, build and clang-tidy."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys


def resolve(index: Path, source: Path, distro: str, url: str) -> list[dict]:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", distro):
        raise ValueError(f"Invalid ROS distribution: {distro!r}")
    distribution = index / "distributions" / f"{distro}.yaml"
    if not distribution.exists():
        print(f"No Index distribution for {distro}, skipping Index dependencies.")
        return []

    # Use the same manifest and dependency rules as registration and the sweep.
    sys.path.insert(0, str(index.resolve() / "scripts"))
    from infer_index_dependencies import infer_dependencies, read_package_manifests
    from registry_load import canonical_url, load_distribution
    from sweep_matrix import dependency_context

    manifests = read_package_manifests(source, distro)
    doc = load_distribution(distribution)
    repos = doc["repositories"]
    # The caller can be an unregistered repository, a fork or a newer revision
    # with a different package list. Never import a second copy from the Index.
    for name, spec in list(repos.items()):
        if canonical_url(spec["url"]) == canonical_url(url) or manifests.keys() & spec["packages"].keys():
            del repos[name]
    registered = {package for spec in repos.values() for package in spec["packages"]}
    caller = {"packages": {name: {} for name in manifests}}
    infer_dependencies(caller, registered, manifests)
    repos["@caller"] = caller
    return dependency_context(doc, "@caller")["dependency_repositories"]


def checkout(root: Path, dependency: dict) -> dict:
    name = dependency["repo_name"]
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
        raise ValueError(f"Invalid repository key: {name!r}")
    url = dependency["repository"]
    ref = dependency.get("checkout_ref")
    if not ref:
        prefix = {"branch": "refs/heads/", "tag": "refs/tags/", "sha": ""}[dependency["ref_kind"]]
        ref = prefix + dependency["ref_value"]
    if not url.startswith("https://") or not (url + ref).isprintable() or ref.startswith("-"):
        raise ValueError(f"Invalid repository or ref for {name}")

    path = root / name
    path.mkdir(parents=True)
    git = ["git", "-C", str(path)]
    subprocess.run([*git, "init", "--quiet"], check=True)
    subprocess.run([*git, "fetch", "--quiet", "--depth=1", "--", url, ref], check=True)
    subprocess.run([*git, "checkout", "--quiet", "--detach", "FETCH_HEAD"], check=True)
    sha = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    print(f"Checked out {name} at {sha}")
    return {"repo_name": name, "repository": url, "checkout_ref": sha}


if __name__ == "__main__":
    pinned = os.environ.get("PINNED")
    if pinned:
        dependencies = json.loads(pinned)
    else:
        repo = os.environ["GITHUB_REPOSITORY"]
        source = Path("src") / repo.split("/")[-1]
        dependencies = resolve(Path("index"), source, os.environ["ROS_DISTRO"], f"https://github.com/{repo}")
    resolved = [checkout(Path("src/index-dependencies"), dep) for dep in dependencies]
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print(f"pinned={json.dumps(resolved)}", file=output)
