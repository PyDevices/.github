# GitHub Actions workflows

What exists, in which repository, and why. The procedures are in
[release a package](../guides/release-a-package.md) and
[build and publish documentation](../guides/build-and-publish-docs.md); the
design of the release chain is in [the release chain](../how-it-works/release-chain.md).
Inputs, secrets and tags are in [release workflows](release-workflows.md).

## Reusable workflows in this repository

| Workflow | Purpose |
|---|---|
| `reusable-prepare-release-pr.yml` | Open the release PR: compute a version suggestion, write `VERSION` and `CHANGELOG.md`, open or update the PR |
| `reusable-tag-on-release-merge.yml` | On a merged `VERSION` change, create the `vX.Y.Z` tag and GitHub Release with the App token |
| `reusable-notify-firmware-canary.yml` | Send a published module release tag to the firmware canary |
| `reusable-publish-release-packages.yml` | The whole release chain: resolve the tag, build, attach assets, request library-index publication, tell the caller to publish to PyPI, report health |
| `reusable-report-pypi-result.yml` | Report a caller-side PyPI upload to Release Health ([why the upload is caller-side](../guides/publish-to-pypi.md)) |
| `reusable-verify-release.yml` | After the caller's PyPI upload, install the release from PyPI in a clean venv and check the GitHub release's wheels and sdist match PyPI's ([verify the release](../guides/publish-to-pypi.md#verify-the-release)) |
| `reusable-dependency-bounds.yml` | Run a package's tests twice in fresh environments: once with its runtime requirements at their declared minimums, once at their latest ([dependency bounds](#dependency-bounds)) |
| `reusable-build-pure-python-distribution.yml` | sdist and wheel for a pure-Python package |
| `reusable-build-native-and-wasm-wheels.yml` | cibuildwheel: Linux, Windows, Android and Pyodide wasm32 |
| `reusable-build-omnipython-distributions.yml` | The `omnipython` and `omnipython-desktop` distributions, derived from `lib/` and `utils/` |
| `reusable-request-mip-publication.yml` | Dispatch into the library index's publication queue in `lib`, once per profile |
| `reusable-validate-pyscript-filesystem-toml.yml` | Check a `*.toml` filesystem map against the tree it claims to mirror |
| `reusable-release-pr-check.yml` | Check the version and changelog of a release pull request, and say whether it changes nothing else, so the caller can skip its tests ([the workflow](../../.github/workflows/reusable-release-pr-check.yml) shows the caller) |
| `reusable-style-check.yml` | Fail a pull request on the mechanical house-style rules ([the style check](#the-style-check)) |
| `reusable-gate.yml` | One always-running job to use as a repository's only required check: it waits for every other check on the commit and fails if one failed ([the gate](#the-gate)) |
| `reusable-docs-site.yml` | Build the whole documentation site with the caller's pages in it, fail on the caller's warnings, and after a push to `main` ask Read the Docs to rebuild ([build and publish documentation](../guides/build-and-publish-docs.md#warnings)) |

Callers name a reusable by tag (`@publishing-vN`), never by branch, except
`reusable-docs-site.yml`: Read the Docs builds the site from `main`, so its
callers check against `@main` too. The build
workflows that need this repository's scripts check it out at
`publishing-tools-ref`, which defaults to the tag the workflow itself is at.

## Workflows that run here

| Workflow | Trigger | What it does |
|---|---|---|
| `checks.yml` | push to `main`, pull request | actionlint over the workflows; a YAML parse of each; the site generator's idempotency check against fresh clones of the repositories it writes to; a check that the reusables' references agree on one tag; `ruff` over `scripts/` and `tests/`; the script tests; the documentation site, gathered from every library |
| `release-health.yml` | `repository_dispatch` from a publish run | Fold the report into `release-health/data.json` and regenerate `RELEASE_HEALTH.md` |
| `hero-check.yml` | daily, and by hand | Load each published demo in a browser; open or update an issue when one is dead |
| `cold-eyes-review.yml` | quarterly, and by hand | Open the [review issue](../guides/maintenance-schedule.md#quarterly) |

## Releasing

Seven repositories release through the reusable chain. Six of them
(`omnipython`, `pygraphics`, `audiodsp`, `audioinstruments`, `audioeffects` and `mcuctl`) carry a
`prepare-release.yml`, `tag-release.yml` and `publish-release-packages.yml`
trio. The first two are one-job callers; `publish-release-packages.yml` supplies
what differs, the build kind, the distribution name and the MIP profile:

| Repository | `build-kind` | Distribution | MIP profile |
|---|---|---|---|
| `omnipython` | `omnipython-multi` | `omnipython` (and `omnipython-desktop`) | `omnipython` |
| `pygraphics` | `native-and-wasm` | `omnipython-pygraphics` | `pygraphics` |
| `audiodsp` | `native-and-wasm` | `omnipython-audiodsp` | none |
| `audioinstruments` | `pure-python` | `omnipython-audioinstruments` | `audioinstruments` |
| `audioeffects` | `pure-python` | `omnipython-audioeffects` | `audioeffects` |
| `mcuctl` | `pure-python` | `mcuctl` | none |
| `omnipython-lvgl` | `native-and-wasm` | `omnipython-lvgl` | none |

`publish-release-packages.yml` triggers on a published GitHub Release, or on
`workflow_dispatch` with an exact `vX.Y.Z` tag to retry. `prepare-release.yml`
triggers only on `workflow_dispatch`, with an optional `version` input.
`tag-release.yml` triggers on a push to `main` that touches `VERSION`.
`omnipython-lvgl` has no prepare or tag workflow: its `release.yml` does both
(below).

`audiodsp` runs a `parity` job (the `tests/parity/verify_*.py` gates and every
DSP probe) before its publish job. `audioeffects` runs its `tests.yml` as
a gate before its publish job.

Releases that don't use the trio:

| Repository | Workflow | Role |
|---|---|---|
| `omnipython-lvgl` | `release.yml` | By hand: with `mode=dry-run`, run every gate and change nothing; with `mode=release`, also write the next version to `VERSION` on `main` and publish a GitHub Release, which starts `publish-release-packages.yml` |
| `omnipython` | `tag-package-release.yml`, `publish-package-release.yml` | Release the `palettes` and `pdwidgets` folders on their own `palettes-vX.Y.Z` and `pdwidgets-vX.Y.Z` tags: build the distribution from the folder at the tag and upload it to PyPI, then ask the library index for it |
| `omnipython` | `publish-lib-boards.yml` | Ask the library index for board configurations and drivers when they merge |
| `mcuctl` | `publish-vsix.yml` | Build the VS Code extension and publish it to VS Marketplace and Open VSX (`VSCE_PAT`, `OVSX_PAT`, both optional) |
| `android-runner` | `release_apk.yml` | Build the APK that `omnipython/bin/android.py --install-apk` downloads |

> A Release created with `GITHUB_TOKEN` doesn't trigger `on: release`
> workflows. That is why `reusable-tag-on-release-merge.yml` and
> `omnipython-lvgl`'s `release.yml` create the Release with an App token.

## The library index

| Repository | Workflow | Role |
|---|---|---|
| `lib` | `publish.yml` | Record each `publish-package-release` dispatch in `pins.json`, build the library index from the pins and deploy it. Builds queue in `omnipython-lib-publication-queue`, deploys in `omnipython-lib-deploy-queue` |
| `lib` | `adafruit-refresh.yml` | Request a build when Adafruit's bundle has a new release |
| `lib` | `test.yml` | The builder's tests |

## Testing and validation

| Repository | Workflows |
|---|---|
| `omnipython` | `tests.yml`; `palettes.yml` and `pdwidgets.yml` for those folders; `validate-pyscript-filesystem-toml.yml` |
| `pygraphics` | `tests.yml` (pure Python, then the native extension with `PYGRAPHICS_TEST_NATIVE=1`); `validate-pyscript-filesystem-toml.yml` |
| `audiodsp` | `test-cpython.yml`, `clean-build.yml`, `lint.yml`, `android-wheels.yml`; the parity gates also rerun at release time |
| `audioinstruments` | `ci.yml` |
| `audioeffects` | `tests.yml`, `lint.yml` |
| `omnipython-lvgl` | `generator-checks.yml`, `linux-integration.yml`, `font-drift.yml` |
| `gallery` | `manifests.yml` (install-manifest freshness) |
| `.github` (this repository) | `checks.yml` |

## The style check

`reusable-style-check.yml` runs `scripts/style_check.py` in the caller's tree. It
fails on four things a machine can judge:

1. A Python file that doesn't start with the three SPDX lines: one or more
   `SPDX-FileCopyrightText` lines, a bare `#`, then `SPDX-License-Identifier`.
   Any holder passes, so third-party files keep their own. A shebang or a
   coding line may come first.
2. A Sphinx role (`:class:`, `:func:`, `:ref:`, `:const:` and the rest) or field
   (`:param:`, `:returns:` and the rest) in a docstring. Only docstrings count,
   found with `ast`; comments and ordinary strings, such as a template that
   writes docstrings, are left alone.
3. A link to this repository from a README or a page under `docs/`. This
   repository is exempt.
4. A badge row or a status banner in the root `README.md`.

On a pull request it reads only the files the PR changed, which takes seconds. On
a manual or scheduled run it reads every tracked file. A caller is one job:

```yaml
name: Style
on:
  pull_request:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  style:
    uses: PyDevices/.github/.github/workflows/reusable-style-check.yml@publishing-vN
```

Code that isn't ours goes in `.style-exclude` at the caller's root, one glob per
line with `#` for comments. A glob with no `/` matches a file name anywhere, one
with a `/` is anchored at the root, a trailing `/` takes a whole folder, and `**`
crosses folders. Prefer a folder glob to a list of files.

## The gate

Most workflows are path-filtered, so requiring one of them blocks a pull request
that never triggers it. Require `gate / gate` instead: one check on every
commit that fails if any other check failed and passes once they have all
finished.

`reusable-gate.yml` never waits for another check. Its job, `gate / evaluate`,
reads the commit's check runs, commit statuses and workflow runs, posts the
verdict as the `gate / gate` check through the Checks API and ends. Anything
queued or running leaves `gate / gate` in progress, so a gate never holds a
runner that the checks it waits for need. The caller runs it again whenever
another workflow starts or completes or a status changes, and once an hour in
case an event was missed. Only when nothing is pending does it wait, up to 90
seconds, for two identical complete snapshots before it posts success, since
workflows can start late.

A failure, cancellation, timeout, `action_required` or `startup_failure`
fails it. It ignores its own checks, skipped and neutral results, and any
check or job with `macos` in its name, so a short macOS runner pool never
blocks a merge. With no other checks, such as a docs-only change where
everything is filtered out, it passes. Re-running a failed job that then
passes turns the gate green. Re-running a finished workflow raises no event,
so the gate keeps its last verdict until that workflow completes again. A
pull request from a fork, or from Dependabot, has a read-only token: its
verdict comes from the next `workflow_run` evaluation, or the hourly one when
no other workflow runs on it.

A caller is one file, `.github/workflows/gate.yml`:

```yaml
name: Gate
on:
  pull_request:
    types: [opened, synchronize, reopened]
  push:
    branches: [main]
  merge_group:
  workflow_run:
    workflows: ["*"]
    types: [requested, completed]
  status:
  schedule:
    - cron: "17 * * * *"
permissions:
  actions: read
  checks: write
  statuses: read
  contents: read
  pull-requests: read
jobs:
  gate:
    if: github.event_name != 'workflow_run' || github.event.workflow_run.name != 'Gate'
    uses: PyDevices/.github/.github/workflows/reusable-gate.yml@publishing-v41
```

The workflow must be named `Gate`, which keeps its own runs from starting it
again. There is no `concurrency` block, so no Gate run is ever cancelled:
evaluations of one commit may run side by side, and each stamps its verdict
with the time of the snapshot it came from, so an older one never replaces a
newer one. `timeout-minutes` is still
accepted and no longer used. `runs-on` picks the runner, a label or a JSON
array of labels.

The events that re-run the gate come from the default branch's copy of
`gate.yml`. So the pull request that first adds this caller, or moves a
repository to it from the polling gate, gets no re-evaluation of its own: once
its other checks finish, re-run its `gate / evaluate` job
(`gh run rerun <run id>`) and `gate / gate` takes its verdict.

## Dependency bounds

A package's declared minimums rot quietly: tests run against whatever is
newest, so nothing notices when `numpy>=1.20` stops installing on the Python
the package supports. `reusable-dependency-bounds.yml` runs the tests twice.
The `lowest` job installs the runtime requirements from `pyproject.toml` at
their declared minimums (`uv --resolution lowest-direct`), then the
`install-target`'s extras, such as the test tools, at their latest. The
`latest` job installs everything at its newest. Each job prints the
`omnipython*` versions it got.

A caller, run when the requirements change and once a week:

```yaml
name: Dependency bounds
on:
  pull_request:
    paths: [pyproject.toml, requirements.txt, .github/workflows/dependency-bounds.yml]
  schedule:
    - cron: "27 9 * * 1"
  workflow_dispatch:

permissions:
  contents: read

jobs:
  bounds:
    uses: PyDevices/.github/.github/workflows/reusable-dependency-bounds.yml@publishing-vN
    with:
      python-version: "3.12"
      lowest-python-version: "3.11"
      install-target: ".[dev]"
      test-command: python -m pytest -q
```

| Input | Default | What it does |
|---|---|---|
| `python-version` | required | Python for the `latest` job, and for `lowest` unless `lowest-python-version` is set |
| `lowest-python-version` | `""` | Python for the `lowest` job: the oldest one the package supports |
| `install-target` | required | The project directory, with extras: `.[dev]` |
| `test-command` | required | Run with bash in the installed environment |
| `floors-file` | `""` | A JSON file of package names and versions, optionally under a `floors` key; the `lowest` job fails unless each installed version equals its entry |
| `allow-prereleases` | `false` | Let the `latest` job pick up pre-releases |

## Pages

| Repository | What it serves |
|---|---|
| `PyDevices.github.io` | The portal and every repository's landing page at `/<repo>/`. Serves from `main` with no workflow |
| `gallery` | `deploy.yml`: the PyScript gallery |
| `lib` | `publish.yml`: the library index |

Every other landing page is generated by
[`scripts/generate_sites.py`](../../scripts/generate_sites.py) into the portal
repository from [`data/repos_db.json`](../../data/repos_db.json). The entry's
`page` field says where a page goes: `portal-root`, `portal-subdir`, `self`,
`self-subpath` or `none`. A landing page is one `index.html` that references
`/assets/chrome/` and `/assets/img/logo.svg` at the portal root.

## Documentation

Read the Docs builds the main project, `palettes`, `pdwidgets` and `pygraphics`
on push through the organization's GitHub App, with `fail_on_warning: true`.
Repositories with a `docs.yml` build the same way in CI (`sphinx-build -W`),
so a warning fails the pull request before it can fail the published build.

## Dependabot

Each repository with workflows has a `dependabot.yml` that watches pinned
action versions, in one grouped weekly pull request.

## Conventions

- Pin actions to a major version (`actions/checkout@v7`).
- Logic shared by more than one repository belongs in a `reusable-*.yml`
  here, called at a pinned `publishing-v*` tag.
- Path filters on `push` and `pull_request`; `workflow_dispatch` on anything
  you might need to run by hand.
- A workflow that writes to another repository needs a token from `secrets`.
  `GITHUB_TOKEN` can't reach across repositories and can't start another
  workflow even within one, hence the App-token pattern for tagging, MIP
  dispatch and the LVGL release.
