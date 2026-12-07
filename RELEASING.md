# Releasing BitchR

A release is a tag `vX.Y.Z` on `main`. Pushing it is all there is to do: the
**Release** workflow checks it, runs the whole CI on it and makes the GitHub
Release, with the CHANGELOG section as notes and the sdist, the wheel, a
standalone binary for Linux (x86_64, arm64) and macOS (arm64, x86_64) and
`SHA256SUMS` attached.

1. Bump `__version__` in `bitchr/__init__.py`.
2. Add `## X.Y.Z — YYYY-MM-DD` at the top of `CHANGELOG.md`.
3. Update `Status: **X.Y.Z**` in `README.md`.
4. Check: `python tools/check_release.py` (CI runs it on every push too).
5. Open a pull request; merge it (squash or rebase) once `ci-ok` is green.
6. Tag the merged commit on `main` and push the tag:

   ```
   git switch main && git pull --ff-only
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

The workflow refuses a tag that is not on `main`, or whose name differs from
`__version__`, the first CHANGELOG section or the README status line. A
version with `a`, `b` or `rc` (e.g. `1.4.0rc1`) becomes a pre-release.

If CI fails on the tag, fix it on `main`, then move the tag
(`git tag -f vX.Y.Z && git push -f origin vX.Y.Z`, admins only) before any
release exists, or make a new patch version after.

## What GitHub enforces

- **main** (ruleset `main`): changes go through a pull request with `ci-ok`
  green and conversations resolved; linear history (squash or rebase, no
  merge commits); no force push, no deletion. Repository admins may bypass.
- **v\* tags** (ruleset `release tags`): cannot be deleted or moved, except
  by repository admins.
- Merged branches are deleted; Dependabot alerts and security updates are on.

PyPI is not published to, by choice. When it is, add a job after
`github-release` using `pypa/gh-action-pypi-publish` with trusted publishing
(an `id-token: write` permission and a `pypi` environment), no token.

## Standalone binaries

`.github/workflows/binaries.yml` builds them with PyInstaller from
`packaging/bitchr.spec` (PyInstaller pinned in `packaging/requirements.txt`),
then runs each against a real `rnsd` before keeping it. Linux binaries are
built on Ubuntu 22.04 and need glibc 2.35 or newer. Locally:

```
pip install . -r packaging/requirements.txt
pyinstaller --clean --noconfirm packaging/bitchr.spec   # → dist/bitchr
```

The macOS binaries are not signed: a downloaded one is stopped by Gatekeeper
until `xattr -d com.apple.quarantine bitchr` (the README says so).
