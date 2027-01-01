# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check or prepare the tag references inside the reusable publishing workflows."""

import argparse
import re
from pathlib import Path

try:
    import yaml
except ImportError:
    raise SystemExit("Install PyYAML in the active Python environment to check publishing refs.") from None


TAG = re.compile(r"publishing-v[0-9]+")
TAG_PREFIX = "refs/tags/"
SIBLING_PREFIX = "PyDevices/.github/.github/workflows/"


def fields(node: yaml.Node | None) -> dict[str, yaml.Node]:
    """Read a workflow mapping."""
    if node is None or node.tag == "tag:yaml.org,2002:null":
        return {}
    if not isinstance(node, yaml.MappingNode):
        raise TypeError(f"Expected a mapping at line {node.start_mark.line + 1}")
    result = {}
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.value in result:
            raise ValueError(f"Expected a unique mapping key at line {key.start_mark.line + 1}")
        if key.value == "<<":
            raise ValueError(f"YAML merge keys are unsupported at line {key.start_mark.line + 1}")
        result[key.value] = value
    return result


def ref_nodes(workflow: yaml.Node | None):
    """Yield each publishing ref's scalar, unchanged prefix and current tag."""
    root = fields(workflow)
    for job in fields(root.get("jobs")).values():
        job_fields = fields(job)
        steps = job_fields.get("steps")
        if isinstance(steps, yaml.SequenceNode):
            for step in steps.value:
                step_uses = fields(step).get("uses")
                if isinstance(step_uses, yaml.ScalarNode) and step_uses.value.startswith("./"):
                    raise ValueError("A local action path resolves against the caller repository")
        uses = job_fields.get("uses")
        if uses is None:
            continue
        if not isinstance(uses, yaml.ScalarNode):
            raise TypeError("A job's uses value must be a scalar")
        if uses.value.startswith("./"):
            raise ValueError("A local workflow path resolves against the caller repository")
        if uses.value.startswith(SIBLING_PREFIX):
            path, _, tag = uses.value.partition("@")
            yield uses, f"{path}@", tag

    triggers = root.get("on")
    if not isinstance(triggers, yaml.MappingNode):
        return
    trigger = fields(fields(triggers).get("workflow_call"))
    inputs = fields(trigger.get("inputs"))
    if "publishing-tools-ref" in inputs:
        default = fields(inputs["publishing-tools-ref"]).get("default")
        if not isinstance(default, yaml.ScalarNode):
            raise ValueError("publishing-tools-ref must have a scalar default")
        yield default, TAG_PREFIX, default.value.removeprefix(TAG_PREFIX)


def publishing_refs(workflows: Path, rewrite: str | None = None) -> str:
    """Require one publishing tag or prepare every reference for a new cut."""
    if rewrite is not None and not TAG.fullmatch(rewrite):
        raise ValueError(f"Invalid publishing tag {rewrite!r}")
    tags = set()
    changes = {}
    for path in sorted(workflows.glob("reusable-*.yml")):
        text = path.read_bytes().decode("utf-8")
        edits = {}
        try:
            for node, prefix, tag in ref_nodes(yaml.compose(text, Loader=yaml.SafeLoader)):
                if not TAG.fullmatch(tag) or (rewrite is None and node.value != prefix + tag):
                    raise ValueError(f"Invalid publishing ref {node.value!r} at line {node.start_mark.line + 1}")
                if prefix.startswith(SIBLING_PREFIX):
                    sibling = prefix.removeprefix(SIBLING_PREFIX).removesuffix("@")
                    if not (workflows / sibling).is_file():
                        raise ValueError(f"Missing sibling workflow {sibling!r} at line {node.start_mark.line + 1}")
                tags.add(tag)
                if rewrite is not None and node.value != prefix + rewrite:
                    start, end = node.start_mark.index, node.end_mark.index
                    quote = node.style or ""
                    if quote not in ("", "'", '"') or not text[start:end].startswith(quote or node.value):
                        raise ValueError(f"Cannot rewrite this scalar at line {node.start_mark.line + 1}")
                    edits[start, end] = f"{quote}{prefix}{rewrite}{quote}"
        except (TypeError, ValueError, yaml.YAMLError) as error:
            raise ValueError(f"{path.name}: {error}") from error
        for start, end in sorted(edits, reverse=True):
            text = text[:start] + edits[start, end] + text[end:]
        if edits:
            changes[path] = text
    if not tags or (rewrite is None and len(tags) != 1):
        raise ValueError(f"Expected one publishing tag, found {', '.join(sorted(tags)) or 'none'}")
    for path, text in changes.items():
        path.write_bytes(text.encode("utf-8"))
    return rewrite if rewrite is not None else tags.pop()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rewrite", metavar="TAG", help="Prepare the workflow files without tagging or pushing")
    args = parser.parse_args()
    workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
    try:
        tag = publishing_refs(workflows, args.rewrite)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from error
    print(f"OK: every publishing ref is {tag}")


if __name__ == "__main__":
    main()
