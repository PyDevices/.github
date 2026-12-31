# The release chain

This is how a package version gets from a merged pull request to PyPI and the
library index at [lib.omnipython.org](https://lib.omnipython.org). The
organization-wide release machinery lives in this repository because it
governs every publishing repository: the reusable workflows, the tag contract
and the shared credentials. Each repository's own publishing notes cover only
what its release produces, such as `omnipython`'s dynamically discovered
package set. They add build and test detail; they don't replace what's here.

To run a release, see [release a package](../guides/release-a-package.md). For
the tables of inputs, secrets and tags, see
[release workflows](../reference/release-workflows.md).

## The release event

A published GitHub Release named `vX.Y.Z` is the authoritative event. The tag
selects the exact files to build and `X.Y.Z` becomes the package version. A
manual run only retries an existing tag.

Choosing the version is the organization's one deliberate exception to full
automation. The chain removes the manual tag, push and release steps around
that choice:

1. **Prepare release** (`workflow_dispatch`) opens a pull request that carries
   `VERSION` and `CHANGELOG.md`.
2. A person confirms or edits the version on that pull request and merges it.
3. **Tag release** sees the merged `VERSION` change on `main` and creates the
   tag and the GitHub Release, using the GitHub App's token. The token matters:
   a Release made with the default `GITHUB_TOKEN` doesn't trigger
   `on: release` workflows, so the publish run would never start.
4. **Publish release packages** runs on the Release event.

## How the publish run is wired

`reusable-publish-release-packages.yml` is the whole per-repository chain, as
jobs inside one reusable workflow. It resolves the tag, runs exactly one build
(`build-pure-python`, `build-native-and-wasm` or `build-omnipython-multi`,
chosen by `build-kind`), attaches the built files to the Release, requests
library-index publication, tells the caller to upload to PyPI, and reports
to the Release Health dashboard.
It replaced five near-identical copies of the same three jobs. The PyPI upload
is the one step that has to live in the caller
([why](../guides/publish-to-pypi.md#why-the-upload-is-in-the-caller)).

Each publishing repository has thin callers (`prepare-release.yml`,
`tag-release.yml`, `publish-release-packages.yml`) that each call one reusable
workflow and supply only what differs.
[Workflows](../reference/workflows.md) lists the callers and what each passes.

Some repositories wrap the chain in more jobs. `audiodsp` runs parity gates
and a credentials check first, and an `expected-wheel-count` that has to follow
`requires-python` by hand. `audioeffects` runs its tests as a gate before its `pure-python` build.

Changing a reusable workflow's contract is an automation rollout, not a
package release. Validate it on its own, cut a new publishing tag, move the
callers deliberately, and only then use that tag for package versions.

## The tag contract

A caller pins a reusable workflow at a tag, not a branch:

```yaml
uses: PyDevices/.github/.github/workflows/reusable-publish-release-packages.yml@publishing-vN
```

A change here therefore doesn't alter any release until a caller moves its
tag. The tags are immutable by policy and by an active tag ruleset that blocks
moving or deleting one: a bad tag is fixed by a new one.

The coordinator also calls four sibling reusables, and those calls name the
same tag by full path. A local `./` path doesn't work: in a called workflow it
resolves against the consumer's repository, so the consumer's run dies at
startup with no jobs. Three reusables also check out this repository's
`scripts/` at `publishing-tools-ref`, so that default has to name the same tag
too. Keeping every one of those references equal to the tag being cut is
mechanical work, which is why `scripts/cut_publishing_tag.sh` is the only way
a tag is cut: it rewrites them all, merges that one change through a pull
request once the gate passes, and tags the merge commit. The `sibling-refs` job in `checks.yml` refuses a tree where any
disagree or use `./`.

## What the `omnipython` release contains

The release is everything in `lib/`, though the two ecosystems package it
differently:

- **One wheel, a package per family.** On PyPI it's the `omnipython`
  distribution. On the library index each family in `lib/` is its own package,
  so a board can install `wifi_manager` without the rest, and `omnipython`
  requires them all except `bledev`. A family's `packages/<name>/manifest.py`
  names its files and what it requires. The published package keeps those
  requirements as dependencies instead of copying the files in, so two packages
  never carry the same module. The build fails if a file in `lib/` belongs to no
  family or to two.
- **A microcontroller gets only what can run on one.** `displaydev`, `audiodev`
  and `multimer` each carry platform backends, many of them desktop, browser or
  Android code. The source repository's `mip-split.toml` names the host-only
  modules; they ship in `omnipython-desktop` instead, and each package lists its
  files one by one so the install list is the manifest. A name in the file that
  no longer exists fails the sync, and so does a device-side module that
  imports a host-only one at module scope. A new backend nobody classified
  ships to the device, so forgetting costs one extra file on a board, never a
  missing import on a host.
- **`bledev` stays a separate install.** A board without a radio doesn't carry
  BLE. On PyPI the code is in the `omnipython` wheel, and `pypi-extras` in
  `mip-split.toml` makes an extra such as `pip install "omnipython[ble]"`.
- **A top-level directory can publish under its own name.** A section that is
  only `top-level = true` publishes `<repo>/<name>/` as the package `<name>`,
  with the directory's `manifest.py` as the single source for its description,
  `require()` lines and files. The build fails if a listed name isn't a
  directory at the repository root.
- **A top-level package can also ride in `omnipython-desktop`.** Adding
  `pypi-desktop = true` to its section copies the files its `package.json`
  lists into the wheel, fetching any pinned upstream URL (midiports carries
  `adafruit_midi` this way), so `pip install omnipython-desktop` gives what
  `mip` gives. The wheel build reads the key; the library build ignores it.
- Every publishable entry under `utils/`, and everything publishable in
  `board_configs/desktop/`, is bundled into `omnipython-desktop`, which depends
  on `omnipython`. All artifacts from one release share a version.
- Board configs and drivers are on the library index too, published from the
  merge that changed them ([the library index](#the-library-index)).

Adding or removing a publishable entry under `lib/` or `utils/` therefore
changes the next release automatically, so review the generated package set
when you prepare a release. Committed root TOML files such as
`omnipython-desktop.toml` and `gallery.toml` are PyScript filesystem mappings,
not package metadata; their CI validation has to pass before a release.

## The LVGL release

`omnipython-lvgl` carries the binding generator, its three ports and the
`omnipython-lvgl` wheel. Its `release.yml` is the release entry point. It
validates an exact commit SHA or `vX.Y.Z` tag, runs the Linux integration
matrix, and in `release` mode writes the next version to `VERSION` on `main`
and publishes a GitHub Release with an App token, for the reason given above.
That Release starts the ordinary `native-and-wasm` publish for
`omnipython-lvgl`, with no `mip-profile`. Mode `dry-run` runs every gate and
changes nothing.

## The library index

`PyDevices/lib` builds and serves the library index. Its `publish.yml` is the
whole publication step: every release reaches it, pre-releases included.

**Request.** `reusable-request-mip-publication.yml` mints an App token scoped
to `lib` and sends one `publish-package-release` dispatch per profile in the
`mip-profile` input, naming the source repository, the exact tag and the
version. Despite its name, it asks only the library index. It then waits, five
minutes by default, for `lib`'s `pins.json` on `main` to name that tag for
each profile, and fails if it doesn't: GitHub accepts a dispatch whether or not
a run ever starts. A pin that a later release of the same repository has
already moved past the tag counts as recorded.

**Record.** A `record` job commits the release's profile and tag to
`pins.json` at once and outside the queue, because GitHub's concurrency group
holds one running and one pending job and a newer pending job replaces an
older one, which would lose the older request's pin. `pins.json` names the
repository each profile may come from, and refuses a request from another.

**Build and deploy.** Only the build and the deploy queue: builds in the
`omnipython-lib-publication-queue` group and deploys in
`omnipython-lib-deploy-queue`, both with `cancel-in-progress: false`. Each
build checks out `main`, so it carries every pin recorded before it started,
and rebuilds every package from the pins with `tools/libbuild.py` from the
pinned `omnipython` checkout. It checks the built index has every package at
its pinned version and that no name is also one of micropython-lib's, then
deploys with `actions/deploy-pages`.

A merge to `omnipython` that touches `board_configs/` or `drivers/` sends the
same dispatch with the `boards` profile, so a board or driver is published when
it merges; the next `omnipython` release clears that pin. To rebuild without
a release, run `publish.yml` by hand with the inputs empty; to try a library
commit before it's released, give `test-root-ref`, which deploys the build and
records nothing.

## The Release Health dashboard

Every publish run, successful or not, ends with a `report-release-health` job.
It's `continue-on-error`, so a reporting failure never fails the release. It
sends a `repository_dispatch` of type `release-health` to this repository with
the outcome of each stage: assets, the library-index request (the `MIP`
column) and PyPI. A release headed for
PyPI reports `pypi` as `pending`, because that upload runs later in
the caller; the caller's `report-pypi` job then sends a partial report that
fills in the outcome on the same row.

`release-health.yml` folds the payload into
[`release-health/data.json`](../../release-health/data.json) and regenerates
[`RELEASE_HEALTH.md`](../../RELEASE_HEALTH.md): one row per distribution,
linked to the run that produced it.
