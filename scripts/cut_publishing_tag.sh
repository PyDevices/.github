#!/usr/bin/env bash
# Cut publishing-vN: the only way a publishing tag is made.
#
# A publishing tag has to contain the workflows it runs, and a reusable
# workflow cannot call a sibling by ./ path (that resolves against the
# consumer's repository -- .github#47). So the coordinator names its four
# siblings by full path at a literal tag, and this script is what keeps that
# literal equal to the tag being cut: it rewrites the refs and tags a commit
# that carries them.
#
# main only takes a change whose `gate / gate` check passed, so the rewrite
# goes through a pull request: the script pushes it on its own branch, opens
# the pull request, waits for the gate, merges it pinned to the commit it
# pushed, and tags the merge commit. If the gate fails or times out it stops
# with the pull request open and no tag. When every ref already names the
# tag, it tags main as it stands. Run it on a clean main with `gh` signed in.
#
# Usage: scripts/cut_publishing_tag.sh N   (the number, e.g. 11)
set -euo pipefail
N="${1:?usage: cut_publishing_tag.sh N}"
[[ "$N" =~ ^[0-9]+$ ]] || { echo "N must be a number, got: $N" >&2; exit 1; }
TAG="publishing-v$N"
REPO="PyDevices/.github"
GATE="gate / gate"
WAIT_MINUTES="${WAIT_MINUTES:-150}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
[[ "$(git branch --show-current)" == "main" ]] || { echo "cut from main, not $(git branch --show-current)" >&2; exit 1; }
[[ -z "$(git status --porcelain)" ]] || { echo "working tree is not clean" >&2; exit 1; }
git fetch -q origin
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || { echo "main is not level with origin/main" >&2; exit 1; }
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && { echo "$TAG already exists; tags are immutable, pick the next number" >&2; exit 1; }
python3 scripts/publishing_refs.py --rewrite "$TAG"
python3 scripts/publishing_refs.py

tag_and_push() {
    git tag -a "$TAG" -m "$TAG, cut by scripts/cut_publishing_tag.sh at $(git rev-parse --short "$1")" "$1"
    git push -q origin "$TAG"
    echo "cut $TAG at $(git rev-parse --short "$1")"
}

if git diff --quiet; then
    echo "every ref already names $TAG; tagging main"
    tag_and_push HEAD
    exit 0
fi

BASE=$(git rev-parse HEAD)
BRANCH="publishing/$TAG"
TITLE="$TAG: every sibling ref and tools-ref default names its own tag"
git switch -q -c "$BRANCH"
git add .github/workflows/reusable-*.yml
git commit -qm "$TITLE"
HEAD_SHA=$(git rev-parse HEAD)
git push -q -u origin "$BRANCH"
URL=$(gh pr create --repo "$REPO" --base main --head "$BRANCH" --title "$TITLE" \
    --body "Rewrites every sibling ref and the publishing-tools-ref default in the reusable workflows to \`$TAG\`, so the tag cut from this commit runs its own siblings. Opened by \`scripts/cut_publishing_tag.sh\`, which tags the merge commit once \`$GATE\` passes.")
PR=${URL##*/}
echo "opened $URL"

# The pull request must be exactly the rewrite made here: one commit, the
# pushed head, and the same files with the same contents.
stop() { echo "$1" >&2; echo "left $URL open; no tag was made" >&2; exit 1; }
[[ "$(gh pr view "$PR" --repo "$REPO" --json headRefOid --jq .headRefOid)" == "$HEAD_SHA" ]] \
    || stop "the pull request's head is not the commit this script pushed"
[[ "$(gh pr view "$PR" --repo "$REPO" --json commits --jq '.commits | length')" == 1 ]] \
    || stop "the pull request has more than the one rewrite commit"
want=$(git diff --name-only "$BASE" "$HEAD_SHA" | while read -r f; do
    echo "$f $(git rev-parse "$HEAD_SHA:$f")"; done | sort)
got=$(gh api --paginate "repos/$REPO/pulls/$PR/files" --jq '.[] | "\(.filename) \(.sha)"' | sort)
[[ "$want" == "$got" ]] || stop "the pull request's diff is not the ref rewrite this script made"

echo "waiting for $GATE on ${HEAD_SHA:0:8} (up to $WAIT_MINUTES min)"
deadline=$(( $(date +%s) + WAIT_MINUTES * 60 ))
while :; do
    result=$(gh api "repos/$REPO/commits/$HEAD_SHA/check-runs?check_name=$(printf %s "$GATE" | sed 's/ /%20/g; s#/#%2F#g')" \
        --jq '[.check_runs[] | "\(.status) \(.conclusion)"] | first // "none"') || result="unreadable"
    case "$result" in
        "completed success") break ;;
        completed*) stop "$GATE finished as '${result#completed }'" ;;
    esac
    (( $(date +%s) < deadline )) || stop "$GATE did not finish within $WAIT_MINUTES minutes (last: $result)"
    sleep 30
done

gh pr merge "$PR" --repo "$REPO" --squash --match-head-commit "$HEAD_SHA" --delete-branch
MERGED=$(gh pr view "$PR" --repo "$REPO" --json mergeCommit --jq .mergeCommit.oid)
[[ -n "$MERGED" && "$MERGED" != null ]] || stop "the merge left no merge commit to tag"
git switch -q main
git branch -q -D "$BRANCH" 2>/dev/null || true
git fetch -q origin
git merge -q --ff-only origin/main
# Check the refs again on the merge commit itself: main may have moved
# while the gate ran.
git -c advice.detachedHead=false checkout -q "$MERGED"
python3 scripts/publishing_refs.py || { git switch -q main; echo "refs on the merge commit ${MERGED:0:8} do not all name $TAG; no tag was made" >&2; exit 1; }
git switch -q main
tag_and_push "$MERGED"
