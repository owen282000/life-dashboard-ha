# Contributing

Thanks for your interest in improving Life Dashboard for Home Assistant.

## Getting started

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

The tests run against the Home Assistant version pinned in `requirements_test.txt`
through `pytest-homeassistant`, the test package Home Assistant publishes with each
release; nothing needs a running Home Assistant.
That file is compiled from `requirements_test.in` with a hash for every package, which pip
checks on install. To change a test dependency, edit `requirements_test.in` and run the `uv pip
compile` command at the top of `requirements_test.txt`; Dependabot does the same once a week.
For a live check, `scripts/sync-to-dev-ha.sh` copies the integration into a Home Assistant
in Docker and restarts it (see the script for the two variables it takes).

## Development guidelines

- **Run the tests and ruff** before opening a PR:

  ```sh
  .venv/bin/python -m pytest
  .venv/bin/ruff check custom_components tests
  .venv/bin/ruff format --check custom_components tests
  ```

  CI also runs hassfest and the HACS validation, so a manifest key out of order or HTML in
  `strings.json` fails there.
- **The payload format belongs to the apps.** What this integration accepts is documented
  in the Android app's [webhook reference](https://github.com/owen282000/life-dashboard-companion-app/blob/main/docs/webhook.md)
  and shared with the iOS app. Parse defensively, never require a field the apps mark
  optional, and never send anything back the app does not expect.
- **A change to the protocol starts with a vector.** The signatures, the answer and what
  the phone does with it are pinned in [protocol/vectors](protocol/vectors), which the apps
  run too. Add or change a case there first, and raise the version in both files.
- **User-facing text lives in `strings.json`**, mirrored in `translations/en.json`; the
  two files stay identical. Translations are welcome as `translations/<locale>.json`.
- **Keep pure logic free of Home Assistant imports.** `payload.py`, `history.py`,
  `sleep.py`, `writeback_queue.py` and `pairing.py` are plain Python
  with plain tests; the Home Assistant glue sits in `__init__.py`, `config_flow.py`,
  `sensor.py`, `button.py`, `image.py`, `statistics.py` and `writeback.py`. Follow that
  split.
- **No health value in a log line above debug, or in diagnostics.** Entity ids, counts
  and codes are fine; what was measured is not.
- **Commit messages** follow the style in the history: `feat:`, `fix:`, `docs:`, `ci:`,
  `build:`, `test:`, `refactor:`, with a subject that says what changed for a user.

## Releasing

Versions are strict semver (`X.Y.Z`) and live in three places that must agree: the
`version` in `manifest.json`, the section in `CHANGELOG.md`, and the git tag, which is the
version without a prefix. A GitHub release on the tag is what the Marketplace and HACS
offer to users.

The Marketplace and HACS install `life_dashboard.zip` from the release (`zip_release` in
`hacs.json`), and its download count is the install count. The `Release zip` workflow builds
and attaches it when a release is published, and fails when the manifest version does not
match the tag. For an older release without the zip, run the workflow by hand with that tag.

A bug in the Marketplace itself goes to
[Home Assistant's issue tracker](https://github.com/home-assistant/core/issues).

## Opening a pull request

1. Create a feature branch
2. Make your changes, with tests where it makes sense
3. Make sure the tests and ruff pass
4. Open a PR describing what changed and why

Small, focused PRs are much easier to review than big ones. When in doubt, open an issue
first to discuss the direction.
