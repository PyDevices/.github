# Release workflows: inputs, secrets and tags

The release chain's moving parts, as tables. How they fit together is in
[the release chain](../how-it-works/release-chain.md).

## What each repository publishes

| Source repository | PyPI | Library index |
|---|---|---|
| `omnipython` | `omnipython` (all of `lib/`) and `omnipython-desktop` | `omnipython` |
| `pygraphics` | `omnipython-pygraphics`: Linux, Windows, Android and WASM wheels | pure-Python `pygraphics` |
| `audiodsp` | `omnipython-audiodsp`: Linux, Windows, macOS, Android and WASM wheels | nothing; the native modules are firmware, built from the usermod source |
| `audioinstruments` | `omnipython-audioinstruments`, pure Python | `audioinstruments` |
| `audioeffects` | `omnipython-audioeffects`, pure Python | `audioeffects` |
| `omnipython-lvgl` | `omnipython-lvgl`: Linux, Windows, Android and WASM wheels | nothing |
| `mcuctl` | `mcuctl` wheel and sdist | nothing |

The `palettes` and `pdwidgets` folders of `omnipython` publish separately, on
`palettes-vX.Y.Z` and `pdwidgets-vX.Y.Z` tags, to PyPI and the library
index. The library index (`PyDevices/lib`, served at
[lib.omnipython.org](https://lib.omnipython.org)) takes every release of every
repository that asks it, pre-releases included.

pip distribution names carry a prefix (`omnipython-` or `omnipython-`);
package names on the library index don't. `omnipython` and
`omnipython-desktop` keep the same name in both. `mcuctl` also publishes its VS Code extension with `publish-vsix.yml`,
outside this chain.

## Preparing and tagging a release

`reusable-prepare-release-pr.yml` accepts these optional inputs:

| Input | Default | Meaning |
|---|---|---|
| `version` | empty | Release version; empty suggests the next patch version |
| `write-version-file` | `true` | Write the version to `VERSION` and stage it |
| `update-changelog` | `true` | Add or convert the release section in `CHANGELOG.md` and stage it |
| `prepare-command` | empty | Run a shell command in the repository root after those updates, with `RELEASE_VERSION` set; stage all modified tracked files |

The preparation fails if no changes are staged. New files made by the command
are not staged unless they are `VERSION` or `CHANGELOG.md` and the matching
input is enabled.

`reusable-tag-on-release-merge.yml` accepts these optional inputs:

| Input | Default | Meaning |
|---|---|---|
| `version-file` | `VERSION` | Plain-text version file, or a `.json` file with a top-level string `version` |
| `release` | empty | Manual recovery: version or commit SHA; empty uses the current version |
| `dry-run` | `false` | Manual recovery: report the version and commit without tagging |

On a push, a change to the file tags a release only if its version changed.
Manual recovery finds the first commit in the current run of that version on
the default branch's first-parent history. Callers must trigger the workflow
when their chosen version file changes.

## Inputs of `reusable-publish-release-packages.yml`

| Input | Meaning |
|---|---|
| `build-kind` | `pure-python`, `native-and-wasm` or `omnipython-multi`; exactly one build runs |
| `distribution-name` | The PyPI distribution name |
| `import-name` | `pure-python` only: the module the smoke test imports |
| `wheel-filename-prefix` | `native-and-wasm` only, for example `omnipython_pygraphics` |
| `expected-wheel-count` | `native-and-wasm` only; `0` accepts any non-empty wheel set |
| `linux-aarch64` | `native-and-wasm` only, from `publishing-v21`: also build Linux aarch64 wheels on a native ARM runner, for 64-bit Raspberry Pi OS and other ARM boards. Count them in `expected-wheel-count` |
| `install-dependencies` | `pure-python` only: install dependencies before the smoke test |
| `checkout-submodules` | Check out submodules before building |
| `mip-profile` | A library-index profile, or a comma-separated list when a repository publishes several packages; empty skips the library index |
| `firmware-canary` | Set to `true` to notify the firmware canary after the release assets and any requested library-index publication are ready. Defaults to `false` |
| `release-ref` | An exact `vX.Y.Z` tag, for a `workflow_dispatch` retry; empty on a release event |
| `working-directory` | `pure-python` only: the directory with `pyproject.toml` |
| `pypi-publish` | Send every release, pre-releases included, to PyPI; see [publish to PyPI](../guides/publish-to-pypi.md) |

A typical call:

```yaml
jobs:
  publish:
    uses: PyDevices/.github/.github/workflows/reusable-publish-release-packages.yml@publishing-vN
    with:
      build-kind: pure-python          # or native-and-wasm, omnipython-multi
      distribution-name: omnipython-palettes
      import-name: palettes
      mip-profile: palettes            # omit to skip the library index
      release-ref: ${{ inputs.release-ref }}
    secrets: inherit
```

## Notify the firmware canary from a natmod release

Add this job to your `natmod.yml` to notify the canary after `release`
succeeds. Use the publishing tag that carries the notification workflow.
The notification sends your repository name and the release tag.

```yaml
  notify-firmware-canary:
    needs: release
    uses: PyDevices/.github/.github/workflows/reusable-notify-firmware-canary.yml@publishing-vN
    with:
      tag: ${{ inputs.tag }}
    secrets: inherit
```

## Secrets

| Secret | Where | Purpose |
|---|---|---|
| `PYDEVICES_APP_ID`, `PYDEVICES_APP_PRIVATE_KEY` | Every publishing repository | Mint short-lived GitHub App tokens: to open release PRs, create tags and Releases (so `on: release` fires), dispatch the library index, notify the firmware canary and send the Release Health report |
| `VSCE_PAT`, `OVSX_PAT` | `mcuctl` only (`publish-vsix.yml`) | VS Marketplace and Open VSX; both optional, the steps skip when unset |

Pushes to `main` with a GitHub App token start matching `push` workflows,
which pushes made with `GITHUB_TOKEN` skip.

PyPI needs no secret: it uses Trusted Publishing; see
[publish to PyPI](../guides/publish-to-pypi.md).

## Tags

`publishing-vN` tags carry the reusable workflows. They're immutable: a tag
ruleset named "publishing tags are immutable" blocks moving or deleting one.
Install PyYAML in the environment you use to cut a tag, and sign `gh` in. Cut a new one with `scripts/cut_publishing_tag.sh N` from a clean `main`.

`main` takes only changes whose `gate / gate` check passed, so the script sends the ref rewrite through a pull request. It pushes the rewrite on a `publishing/publishing-vN` branch, opens the pull request and checks that it holds that one commit and nothing else. Then it waits for the gate (150 minutes at most; set `WAIT_MINUTES` to change that), squash-merges pinned to the commit it pushed, and tags the merge commit. If the gate fails or times out, it stops with the pull request open and no tag. When every ref already names the tag, it tags `main` as it stands.

There's no single current tag; each caller sits on the tag it was last moved
to. To see which, in a clone of a repository:

```bash
grep -rn "PyDevices/\.github.*@publishing" .github/workflows
```

`git ls-remote --tags https://github.com/PyDevices/.github 'publishing-v*'`
lists every tag.

## Tag history to know

- **Never pin `publishing-v10`.** It called its sibling workflows by `./`
  path, which resolves against the consumer's repository, so a consumer's run
  died at startup with no jobs ([.github#47](https://github.com/PyDevices/.github/issues/47)).
  `publishing-v11` and later name the siblings by full path at the tag's own
  name.
- **`publishing-v9` and earlier** name an older tag in their own sibling
  references, so a caller on one runs that older tag's builders. For a retry
  against v9 or earlier, check the nested references first.
- **`publishing-v11`** carries the version-grammar guard before tagging, the
  `## Unreleased` heading converted by the release PR, a release-health push
  that re-folds instead of losing a report, and the MCU split of the MIP
  packages. Its `publishing-tools-ref` defaults still name v6, which is
  harmless because the scripts are identical.
- **`publishing-v14`** added `top-level = true` sections to `mip-split.toml`.
  **`publishing-v15`** added the library-index request. Every tag from
  `publishing-v1` still exists, so a release cut before a contract change can
  be retried against the contract it was built with.
- **`publishing-v31`** stops uploading to TestPyPI: PyPI is the only package
  index, and the Release Health page drops that column.
- **`publishing-v32`** builds omnipython and omnipython-desktop with
  `requires-python >=3.10`, the oldest Python they import on.
- **`publishing-v33`** waits after the library-index request until the index's
  `pins.json` records the release, and fails after `pin-timeout-seconds` (300
  by default) if it doesn't. It also drops the old MIP index's sync workflow.
