# Release checklist

For maintainers, before each release. What is not verified goes into [known limitations](launch/KNOWN_GAPS.md) instead of being left out.

## Quality

- [ ] The Check workflow is green for the commit that is released. It runs by itself for pull requests and `main`, and by hand for other branches
- [ ] The first start follows the README, in a clean folder, for both editions
- [ ] Data from the previous version opens, and the previous version still runs on the new tables (`deploy/compatibility.sh`)
- [ ] The main task in every section completed in a browser, in light and dark, at 1440 and 390 pixels wide
- [ ] No accessibility problem in axe-core
- [ ] `python tools/try_model.py --all` with a strong model: at least 9 of 10 requests understood

## Security

- [ ] `python -m astraforge scan astraforge --fail-on high` finds nothing
- [ ] The security lab finds its planted weaknesses, and none in the application
- [ ] No known vulnerability in `requirements-server.txt` or `astraforge/web/vendor`
- [ ] No credentials, personal details or private paths in the files
- [ ] The [OWASP ASVS self-assessment](security/ASVS.md) is up to date

## Documents and licences

- [ ] The version is the same in `astraforge/__init__.py`, `pyproject.toml` and `CHANGELOG.md`
- [ ] README, release notes and known limitations match the code
- [ ] Every included work allows redistribution and is listed in `THIRD_PARTY_NOTICES.md`

## Publish

- [ ] `python tools/build_release.py release`, twice, gives equal files
- [ ] The release is signed, or the release notes say that it is not
- [ ] The release is marked as a pre-release until the limitations allow more
