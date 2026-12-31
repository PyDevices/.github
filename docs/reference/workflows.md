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
| `reusable-publish-release-packages.yml` | The whole release chain: resolve the tag, build, attach assets, request library-index publication, tell the caller to publish to PyPI, report health |
| `reusable-report-pypi-result.yml` | Report a caller-side PyPI upload to Release Health ([why the upload is caller-side](../guides/publish-to-pypi.md)) |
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
that never triggers it. `reusable-gate.yml` is one job with no path filter. It
polls every 30 seconds for the other check runs and commit statuses on the same
commit, and passes once the set has stayed the same and complete for two polls in
a row. A failure, cancellation, timeout, `action_required` or `startup_failure`
fails it. It ignores its own run, skipped and neutral results, and any check
with `macos` in its name, so a short macOS runner pool never blocks a merge. With
no other checks, such as a docs-only change where everything is filtered out, it
passes. `timeout-minutes` (default 120) sets how long it waits.

Each poll makes two API queries (about 240 requests per hour per gate before
pagination or retries), so gates on several open pull requests can use up
the repository's shared `GITHUB_TOKEN` rate limit.

A caller is one file, `.github/workflows/gate.yml`:

```yaml
name: Gate
on:
  pull_request:
    types: [opened, synchronize, reopened]
  push:
    branches: [main]
  merge_group:
permissions:
  actions: read
  checks: read
  statuses: read
  contents: read
concurrency:
  group: gate-${{ github.ref }}
  cancel-in-progress: true
jobs:
  gate:
    uses: PyDevices/.github/.github/workflows/reusable-gate.yml@publishing-v39
```

The `concurrency` block cancels a superseded gate when a new commit arrives; the
gate also ignores any check named like its own job, so two gates on one commit
never wait on each other. The gate uses `actions: read` to list the jobs in
its own run. The gate has been verified on public repositories. The check
to require is `gate / gate`: the
caller's job name, then the reusable's.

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
