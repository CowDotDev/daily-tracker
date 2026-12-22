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
- [ ] Turn on "Block command line pushes that expose my email" (GitHub, Settings, Emails)
- [ ] Say when to create the repositories

## When the repositories are created

- [ ] Public `daily-tracker`: secret scanning and push protection, Dependabot alerts
      and security updates, private vulnerability reporting, approval for
      first-time contributors' workflows, default `GITHUB_TOKEN` read-only
- [ ] Private `daily-tracker-scratch`
- [ ] `gh secret set PUBLIC_DENYLIST < denylist.txt` on the public repository
- [ ] Branch protection on `main`: `guard` must pass, no force pushes, linear history
