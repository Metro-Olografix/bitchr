# Releasing BitchR

A release is a tag `vX.Y.Z` on `main`. Pushing it is all there is to do: the
**Release** workflow checks it, runs the whole CI on it and makes the GitHub
Release, with the CHANGELOG section as notes and the sdist, the wheel and
`SHA256SUMS` attached.

1. Bump `__version__` in `bitchr/__init__.py`.
2. Add `## X.Y.Z — YYYY-MM-DD` at the top of `CHANGELOG.md`.
3. Update `Status: **X.Y.Z**` in `README.md`.
4. Check: `python tools/check_release.py` (CI runs it on every push too).
5. Commit, tag and push:

   ```
   git commit -am "X.Y.Z: <what changed>"
   git tag vX.Y.Z
   git push origin main vX.Y.Z
   ```

The workflow refuses a tag that is not on `main`, or whose name differs from
`__version__`, the first CHANGELOG section or the README status line. A
version with `a`, `b` or `rc` (e.g. `1.4.0rc1`) becomes a pre-release.

If CI fails on the tag, fix it on `main`, then move the tag
(`git tag -f vX.Y.Z && git push -f origin vX.Y.Z`) before any release exists,
or make a new patch version after.

PyPI is not published to, by choice. When it is, add a job after
`github-release` using `pypa/gh-action-pypi-publish` with trusted publishing
(an `id-token: write` permission and a `pypi` environment), no token.
