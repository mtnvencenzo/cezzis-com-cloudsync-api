#!/usr/bin/env python3
"""Fail when two Cezzis repos would create a Dapr component with the same name.

Dapr component names are environment-wide, not per app:
  * prod (Azure Container Apps): every app's Terraform creates its components in the one shared Container Apps
    environment, so a name another repo already created fails with "a resource with the ID ... already exists".
  * k8s (local cluster and cloud cluster): every app's components are applied to the `cezzis` namespace of that
    cluster, so two manifests with the same metadata.name overwrite each other whatever their `scopes` say.

This scans every sibling `cezzis-com-*` repo next to this one (read-only) and reports names that appear in more
than one repo. Usage:  python3 check_dapr_component_names.py [--repos-dir <parent of the repos>]
"""

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

K8S_DIRS = ("k8s-dep-loc", "k8s-dep-cloudsync")
COMPONENT_DEFAULT = re.compile(
    r'^\s*default\s*=\s*"((?:pubsub|bindings|statestore|secretstore|secret-store)[a-z0-9-]*)"', re.MULTILINE
)
NAME_LINE = re.compile(r"^  name:\s*(\S+)", re.MULTILINE)


def k8s_components(repo: Path):
    """Yield (cluster_dir, component_name, file, has_scopes) for every Component manifest of the repo."""
    for dir_name in K8S_DIRS:
        for manifest in sorted((repo / ".iac" / "dapr" / dir_name).glob("*.y*ml")):
            text = manifest.read_text()
            if not re.search(r"^kind:\s*Component\s*$", text, re.MULTILINE):
                continue
            metadata = text.split("metadata:", 1)[-1]
            match = NAME_LINE.search(metadata)
            if match:
                yield dir_name, match.group(1), manifest, bool(re.search(r"^scopes:", text, re.MULTILINE))


def terraform_components(repo: Path):
    """Yield (component_name, file) for every Terraform variable default that names a Dapr component."""
    variables = repo / ".iac" / "terraform" / "variables.tf"
    if variables.exists():
        for name in COMPONENT_DEFAULT.findall(variables.read_text()):
            yield name, variables


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repos-dir", type=Path, default=Path(__file__).resolve().parents[4])
    args = parser.parse_args()

    repos = sorted(path for path in args.repos_dir.glob("cezzis-com-*") if (path / ".iac").is_dir())
    prod: dict[str, set[str]] = defaultdict(set)
    k8s: dict[tuple[str, str], set[str]] = defaultdict(set)
    errors: list[str] = []
    warnings: list[str] = []

    for repo in repos:
        for name, _ in terraform_components(repo):
            prod[name].add(repo.name)
        for dir_name, name, manifest, has_scopes in k8s_components(repo):
            k8s[(dir_name, name)].add(repo.name)
            if not has_scopes:
                warnings.append(
                    f"[k8s] {repo.name}/{manifest.relative_to(repo)}: component '{name}' has no scopes (every app can use it)"
                )

    for name, owners in sorted(prod.items()):
        if len(owners) > 1:
            errors.append(
                f"[prod] Container Apps environment component '{name}' is defined by: {', '.join(sorted(owners))}"
            )
    for (dir_name, name), owners in sorted(k8s.items()):
        if len(owners) > 1:
            errors.append(f"[k8s {dir_name}] component '{name}' is defined by: {', '.join(sorted(owners))}")

    print(
        f"Scanned {len(repos)} repo(s) in {args.repos_dir}: {sum(len(v) for v in prod.values())} prod and "
        f"{sum(len(v) for v in k8s.values())} k8s component definition(s)."
    )
    for warning in warnings:
        print(f"WARN  {warning}")
    for error in errors:
        print(f"ERROR {error}")
    if errors:
        print("Give each app its own component name (for example pubsub-<app>-app-logs-topic).")
        return 1
    print("OK: no Dapr component name is defined by more than one repo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
