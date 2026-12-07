# Roll back a release

Pick the registry the bad version reached. In every case the rule is to fix
forward with a new version number rather than rewrite history.

**A bad version on PyPI.** Pre-releases are invisible to a default `pip
install`. Yank a bad version from the project page: yank, don't delete, so the
history stays honest and installs stop. The version number is gone for good:
never reuse it.

**A bad publication on the library index.** Pin the profile back to the last
good release: run `publish.yml` in `PyDevices/lib` by hand with that
profile, its repository and the good tag (the command is in
[release a package](release-a-package.md#retry-an-interrupted-publication)).
The run records the pin in `pins.json` and rebuilds every package from the
pins. Check `package/<abi>/<name>/latest.json` on
[lib.omnipython.org](https://lib.omnipython.org) for the version, and
spot-check content too (the bytes behind one file hash), because GitHub Pages
caches for about ten minutes and the version field alone can mislead.

**A bad GitHub Release.** `gh release edit <tag> --draft` hides it at once and
deletes nothing, so you can decide at leisure.

**A bad `publishing-vN` tag.** It can't change silently: a tag ruleset on this
repository blocks moving or deleting one. The fix is a new `publishing-v(N+1)`
cut with `scripts/cut_publishing_tag.sh`; the old tags stay.

## When the release bot fails

The release automation is a GitHub App. It mints every cross-repository token
(`create-github-app-token`, in the reusable workflows), and a failure names the
missing permission or repository in the log. The organization's owners manage
the App's installation and permissions.

- **A red `Tag release` run** usually means the App lost access to the
  repository. The release can proceed by hand: create the tag and the Release
  with `gh release create` as yourself, and publication starts the same way.
- **A stuck dashboard.** The receiver, `release-health.yml`, runs only on
  `repository_dispatch`, so a stuck dashboard means the App can't reach this
  repository. Rows are additive JSON in `release-health/data.json`; you can
  edit it by hand in a pinch and the next event regenerates the page.
- **A stuck library-index queue.** Builds serialize in the
  `omnipython-lib-publication-queue` concurrency group and deploys in
  `omnipython-lib-deploy-queue`, both in `PyDevices/lib`. Cancel the stuck
  run, then run `publish.yml` again with the inputs empty: every request's pin
  was committed before it queued, so a rebuild from the pins carries it.

For triage when a release fails, see [fix a failed release](fix-a-failed-release.md).
