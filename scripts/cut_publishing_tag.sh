#!/usr/bin/env bash
# Cut publishing-vN: the only way a publishing tag is made.
#
# A publishing tag has to contain the workflows it runs, and a reusable
# workflow cannot call a sibling by ./ path (that resolves against the
# consumer's repository -- .github#47). So the coordinator names its four
# siblings by full path at a literal tag, and this script is what keeps that
# literal equal to the tag being cut: it rewrites the refs, commits that one
# change, tags the commit, and pushes both. Run it on a clean main.
#
# Usage: scripts/cut_publishing_tag.sh N   (the number, e.g. 11)
set -euo pipefail
N="${1:?usage: cut_publishing_tag.sh N}"
[[ "$N" =~ ^[0-9]+$ ]] || { echo "N must be a number, got: $N" >&2; exit 1; }
TAG="publishing-v$N"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
[[ "$(git branch --show-current)" == "main" ]] || { echo "cut from main, not $(git branch --show-current)" >&2; exit 1; }
[[ -z "$(git status --porcelain)" ]] || { echo "working tree is not clean" >&2; exit 1; }
git fetch -q origin
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || { echo "main is not level with origin/main" >&2; exit 1; }
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && { echo "$TAG already exists; tags are immutable, pick the next number" >&2; exit 1; }
python3 scripts/publishing_refs.py --rewrite "$TAG"
python3 scripts/publishing_refs.py
if git diff --quiet; then
    echo "every ref already names $TAG; tagging HEAD"
else
    git add .github/workflows/reusable-*.yml
    git commit -qm "$TAG: every sibling ref and tools-ref default names its own tag"
fi
git tag -a "$TAG" -m "$TAG, cut by scripts/cut_publishing_tag.sh at $(git rev-parse --short HEAD)"
git push -q origin main "$TAG"
echo "cut $TAG at $(git rev-parse --short HEAD)"
