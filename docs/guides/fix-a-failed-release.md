# Fix a release that failed

Start with two places. `RELEASE_HEALTH.md` at the root of this repository
shows the last publish outcome for each distribution, updated by every publish
run, pass or fail, with a link to the run. The run's own log names the failing
job.

Two situations are worth recognising before you read the table:

- **A second publication lost, or the index went backwards.** The library
  index commits each request's pin to `pins.json` before the request queues,
  and every build starts from `main`, so a request GitHub replaces in the
  queue still reaches the next build. Read `pins.json`'s history on `lib`'s
  `main` first: if the pin is there, the build or deploy that carried it is
  the one to look at.
- **A package moved repositories.** `pins.json` names the repository each
  profile may be published from, and refuses a request from another. The
  releasing repository's `request-mip-publication` job reports success; only
  the `record` job of `lib`'s own run goes red. Tag in the new repository, then
  change `repository` for the profile in `pins.json` on `lib`'s `main`, listing
  the old one under `formerly`, then record the release again by hand
  ([release a package](release-a-package.md#retry-an-interrupted-publication)).

| Symptom | Meaning and response |
|---|---|
| No publication run after pushing a tag | A tag alone isn't the trigger. Publish the GitHub Release. |
| `VERSION contains ... but the release tag is ...` | Fix and commit `VERSION`, then make a new tag and version with a fresh "Prepare release" run. Don't move a published tag. |
| PyPI duplicate-file response | The caller's `pypi` job sets `skip-existing: true`, so a retry skips files PyPI already has; a changed file needs a new version. |
| PyPI upload didn't run | Check three things: `pypi-publish: true` on the caller, the caller's own `pypi` job ([publish to PyPI](publish-to-pypi.md)), and that the run was on a `v*` tag, which the `pypi` environment requires. |
| PyPI `invalid-publisher` naming `PyDevices/.github` in `job_workflow_ref` | The upload ran inside the reusable workflow, which PyPI can't match. Move it to the caller's `pypi` job on a publishing tag that has `pypi-gate`. |
| A library-index run is queued | Expected: builds and deploys each run one at a time, in order. |
| Pages setup or an action download returns 429, 503 or 504 | Usually transient. Retry the failed job in `lib`'s run and check the live index afterwards. |
| The request job failed: `pins.json still doesn't record` the release | `lib` never recorded it, so its `publish.yml` run is stuck queued or failed. Run that workflow by hand with the profile, repository and tag the error names ([how](release-a-package.md#retry-an-interrupted-publication)). |
| The source workflow passed but the library index is still old | The pin is recorded, so the build or the deploy is behind. Look at the matching `publish.yml` run in `PyDevices/lib` and wait for Pages to deploy. |
| A native wheel platform is missing | Fix the wheel matrix and publish a new version. PyPI can't take a replacement for an existing filename. |
| `RELEASE_HEALTH.md` shows a stale row | The reporting job is `continue-on-error`, so a real failure elsewhere doesn't block it, but an outage of this repository or a missing App installation would. Open the linked run. |

To retry or correct a release, see [release a package](release-a-package.md).
To pull a version back, see [roll back a release](roll-back-a-release.md).
