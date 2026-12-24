# Repository setup, before the first push

Decided: public repository, MIT licence, prepared locally first.

## Local (done)

- [x] `LICENSE`, `SECURITY.md`, `README.md`
- [x] Hooks in `.githooks/` (gitleaks and denylist scan)
- [x] Commit email set to the GitHub noreply address for this clone
- [x] Guard workflow in `.github/workflows/ci.yml`

The plan suggests the `pre-commit` tool. These are plain git hooks instead, so
there is one dependency fewer. `dt dev link` can switch them on later.

## Owner

- [x] Denylist reviewed: the current entries are enough. No development happens on a
      work computer; add its terms here if that changes
- [x] Turn on "Block command line pushes that expose my email" (GitHub, Settings, Emails)
- [x] Say when to create the repositories (public one created 2026-12-22)

## When the repositories are created

- [x] Public `daily-tracker`: secret scanning and push protection, Dependabot alerts
      and security updates, private vulnerability reporting, approval for
      first-time contributors' workflows, default `GITHUB_TOKEN` read-only
- [ ] Private `daily-tracker-scratch`
- [x] `gh secret set PUBLIC_DENYLIST < denylist.txt` on the public repository
- [x] Branch protection on `main`: `guard` must pass, no force pushes, linear history
- [x] An environment named `release` (Settings, Environments), limited to the `main`
      branch. No required reviewers, or every edge build waits for a click
- [x] Actions, General: allow actions from GitHub, `astral-sh` and `EmbarkStudios`

## Before the first stable release

- [x] Push to `main` and check that an edge release appears, with `manifest.json`,
      `attestation.sigstore.json`, `SHA256SUMS`, the installers and three app archives
- [ ] Install an edge build on a device without the repository
      (`DT_CHANNEL=edge`, the `install.sh` from the `edge` release), and update it from
      the tray after the next push
- [ ] `gh attestation verify` one of the downloaded files by hand
- [x] Give `CHANGELOG.md` its version section: `python3 scripts/release.py bump --version
      0.1.0`, merged to `main`. The button does this itself only when it bumps
- [ ] Release the first stable version once CI has passed on `main` (the button does not
      check): Actions, release, Run workflow, bump `none`
      (later ones also happen by themselves when `VERSION` is raised)

The release workflow commits a bumped `VERSION` to `main` when the button asks for a
bump. If branch protection refuses the push, it leaves a `release/vX.Y.Z` branch to
merge.
