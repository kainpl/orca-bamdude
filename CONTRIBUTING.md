# Contributing

Thank you for helping. This page is how the repository works; `CLAUDE.md` holds the code's rules (read it — they
apply to people too).

## Branches

- `dev` — where work lands. **Branch from `dev` and open pull requests against `dev`.**
- `main` — released code only; it moves forward from `dev` when a stable version is released.
- Neither branch is ever force-pushed or deleted.

## Before a pull request

```bash
pip install -r requirements-dev.txt
python -m pytest
ruff check . && ruff format --check .
python tools/build_wheel.py      # dist/orca_bamdude_any.whl
```

- The runtime is the standard library only, and only the host adapter imports `orca`.
- A behaviour change comes with a test that fails without it, a line in `CHANGELOG.md` under `[Unreleased]`, and
  both READMEs updated.
- Conventional commits: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`.

## Releases

Versions follow `X.Y.Z` for stable releases and `X.Y.ZbN` / `X.Y.ZrcN` for pre-releases, independent of BamDude's
versions. To release:

1. Set `__version__` in `src/orca_bamdude/__init__.py`.
2. Rename `## [Unreleased]` in `CHANGELOG.md` to `## [<version>] - <YYYY-MM-DD>` and start a new empty
   `[Unreleased]` above it.
3. A pre-release is tagged on `dev`; a stable release is tagged on `main` after `dev` is fast-forwarded into it.
   Push the tag `v<version>`.
4. A stable release is left a draft: once the `Release` workflow has finished, publish it
   (`gh release edit v<version> --draft=false --latest`, or *Publish release* on GitHub).

The `Release` workflow runs the whole CI, checks that the tag, the version and the changelog agree, and makes the
release with the wheel and its `SHA256SUMS`: a pre-release published, a stable release as a draft. Tags are never
moved or deleted: a broken release is followed by the next version.

### Orca Cloud's Plugin Hub

A stable release is also published to Orca Cloud, as the same wheel, once the repository is connected to the
plugin's listing. Orca Cloud takes `X.Y.Z` versions only, so a pre-release never goes there. Its notes are the
release's, cut to 4000 bytes at a whole entry with a link to the full ones, and `docs/orca-cloud.md` replaces the
listing's description at every release (100 to 10,000 characters; links written in full).

The listing is created once, by hand, from the first stable release (cloud.orcaslicer.com/wiki, *Create a Plugin*
and *Publish from GitHub*):

1. At cloud.orcaslicer.com, signed in to the project's Orca Cloud account: *Plugins → Shared → +*.
2. Upload the release's `orca_bamdude_any.whl`; icon `docs/orca-cloud-icon.png`; name `OrcaBamDude`; the
   description from `docs/orca-cloud.md`; *Version* the release's; *Min. OrcaSlicer version* `2.5.0`; tags such
   as `printer, farm, bamdude`; the release's notes as *Changelog*; *Public plugin* on; *Create plugin*. That starts
   Orca Cloud's automated review, whose result is shown before anything is published.
3. *Edit plugin → GitHub publishing*: connect `kainpl/orca-bamdude`, copy the *Release workflow URL for this
   plugin* and store it as the repository variable `ORCACLOUD_PUBLISH_URL`
   (`gh variable set ORCACLOUD_PUBLISH_URL --repo kainpl/orca-bamdude --body <url>`).

From then on publishing a stable release's draft starts the `Publish to Orca Cloud` workflow
(`publish-orcacloud.yml`), which sends the release's own wheel there, once a build of the tag equals it, through
GitHub's OIDC token: no secret is stored. Orca Cloud refused the token of the `Release` workflow's own run, which the tag started (HTTP 401, 1.0.1),
and took the token of a run that a release's publication started (1.0.2); a release that a workflow publishes itself
starts no other workflow. That is why a stable release waits as a draft for a person to publish it. Without the variable
nothing is sent. The icon stays as set in *Edit plugin*.

A version Orca Cloud has not taken (the run failed, or the release predates this workflow) is uploaded by hand; there
is no separate *New version* button. *Plugins → Shared →* the plugin *→ Edit plugin*: under *Current Plugin Files*
replace the wheel with the release's `orca_bamdude_any.whl`, set *Version* to the release's and its notes as
*Changelog*, *Save changes*. A version sent from GitHub must be higher than the listing's current one.
