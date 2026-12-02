---
name: fission-port
description: Use when porting an automation module of this repository to Fission, i.e. moving it to uv and Python 3.14, bumping sekoia-automation-sdk to 1.29.0+, adding `fission_main()` and the `fission` entry of manifest.json
---

# Porting a module to Fission

A module runs on Fission when its `manifest.json` lists Python versions under
`fission.python-version`. On release, `.github/workflows/build-modules.yml` then calls
`.github/scripts/package-fission.sh`, which builds one zip per listed version from the module's
`uv.lock`, and Fission calls `main.fission_main()`. The Docker image keeps being built and used,
so both entry points must keep working.

Reference ports, to copy from rather than reinvent: `HTTP/` (commits `0ca2033d6`, `f9e9dcbc4`,
`edf43022b`), `DNS/`, `Utils/`, `Sekoia.io/`.

Work in `<Module>/` and run every command from there. Do the steps in order; stop and tell the
user when one is blocked (e.g. a dependency without Python 3.14 support) instead of working
around it.

## 1. Move from Poetry to uv

Skip if the module already has a `uv.lock` and no `poetry.lock`.

Rewrite `pyproject.toml` as PEP 621, using `HTTP/pyproject.toml` as the template:

- `[project]`: `name = "automation-module-<slug>"`, `version` = the manifest version (kept in sync
  with `manifest.json` from now on), `description = ""`, `authors = []`,
  `requires-python = ">=3.14,<4"`.
- `dependencies`: translate each `[tool.poetry.dependencies]` entry. `^X.Y.Z` becomes
  `>=X.Y.Z,<X+1` (`^0.Y.Z` becomes `>=0.Y.Z,<0.Y+1`), `*` becomes no bound. A caret on a
  date-based version (e.g. certifi's `^2023.7.22`) would pin the year: write `>=2023.7.22`
  without an upper bound. Keep the extras of the other dependencies, but drop the `all` extra of
  `sekoia-automation-sdk`, which 1.29.0 no longer has: it becomes `"sekoia-automation-sdk>=1.29.0,<2"`.
  Drop the `python = ...` entry.
- A dependency on a local file (e.g. a vendored sdist, `{path = "sdk.tar.gz"}`) is declared by
  name in `dependencies` and mapped in `[tool.uv.sources]`:

  ```toml
  [tool.uv.sources]
  sentinelone-management-sdk = { path = "sentinel-mgmt-sdk.tar.gz" }
  ```

  The Dockerfile must then copy the file before `uv sync` (see step 3).
- `[dependency-groups] dev`: the former dev dependencies, **minus** black, isort, flake8,
  pytest-flake8 and colorama (replaced by ruff), **plus** `ruff>=0.14`, `mypy` and `pip` (mypy's
  `install_types` needs pip to install the stubs). Keep the pytest plugins (pytest-asyncio,
  pytest-xdist, pytest-env, requests-mock, …) the tests rely on.
- `[tool.uv] package = false`. Remove `[build-system]`, every `[tool.poetry*]`, `[tool.black]`,
  `[tool.isort]`.
- `[tool.ruff]` / `[tool.ruff.lint]` as in HTTP (`line-length = 119`, `target-version = "py314"`).
- `[tool.mypy]`: `python_version = "3.14"`, `packages = ["<module_package>"]`,
  `exclude = ["tests/"]`, plus this override (the SDK ships no `py.typed`):

  ```toml
  [[tool.mypy.overrides]]
  # sekoia-automation-sdk does not ship a py.typed marker
  module = ["sekoia_automation", "sekoia_automation.*"]
  ignore_missing_imports = true
  ```

  Keep the module's other mypy settings only if they are still needed for it to pass.
- Generated code (e.g. protobuf's `*_pb2.py`) is excluded from ruff (`extend-exclude`), mypy
  (`exclude`) and coverage (`omit`).
- `[tool.pytest.ini_options]` and `[tool.coverage.run]`: keep the module's existing ones (they
  encode what its tests need: asyncio mode, env, filterwarnings, …), dropping the flake8 options.

Then:

- Copy `HTTP/mise.toml` as is.
- `rm poetry.lock && uv lock`.
- Make sure the module is listed in `automation-library.code-workspace` (appended at the end of
  `folders`: the list follows the migration order, not the alphabetical one).
- Run the tests (`uv sync --python 3.14 && uv run pytest tests/`; without mise activated, uv may
  pick a newer Python than 3.14). The lock already resolves the latest SDK and the latest
  versions of the dependencies on Python 3.14, so steps 3 and 4 breakages (see there) can show
  up now. Fix them in their own commits, right after this one.

## 2. Remove useless requirements

Every runtime dependency ends up in the Fission archive, so drop the ones the module does not
need. First run `uv run ruff check --select F401 .`: an import that is never used does not
count as a use (remove the import in this step's commit, along with the dependency). Then, for each entry of
`dependencies` and of the `dev` group, look for its use:

- **Runtime dependency**: keep it only if `<module_package>/` or `main.py` imports it
  (`grep -rn "import <name>\|from <name>" <module_package> main.py`, mind the import name differing
  from the distribution name, e.g. `python-dateutil` -> `dateutil`). One imported by the tests
  only (faker, requests-mock, …) moves to the `dev` group. One that is not imported but is
  needed indirectly stays, with a comment saying why (e.g. an optional backend selected by
  configuration). A dependency already pulled by the SDK is still declared if the module imports
  it directly. Conversely, a dependency imported by the module (only `main.py` and the module
  package, not the tests) but only installed transitively (e.g. `requests` in the dev group,
  `pydantic`, `tenacity` or `loguru` through the SDK) is added to `dependencies` with
  `uv add`. List the imported top-level names with
  `grep -rhoE '^\s*(from|import) [A-Za-z_]+' <module_package> main.py | awk '{print $2}' | sort -u`
  and check each one against `dependencies`, ignoring the standard library and the module
  package itself.
- **pytest plugin**: keep it only if the tests use it: pytest-asyncio (`async def` tests or
  `asyncio_mode`), pytest-xdist (`--numprocesses`/`-n`), pytest-env (an `env` entry in the pytest
  options), pytest-aiohttp (`aiohttp_client`/`aiohttp_server` fixtures), pytest-mock (`mocker`
  fixture), …

Use `uv remove <name>`, `uv remove --dev <name>` and `uv add --dev <name>` so `uv.lock` follows,
then run the tests.

## 3. Move to Python 3.14

- `pyproject.toml`: done above (`requires-python`, ruff `target-version`, mypy `python_version`).
- `Dockerfile`: replace it with `HTTP/Dockerfile`. Keep any module-specific step the old one had
  (system packages installed with `apt-get`, extra files copied, a different `ENTRYPOINT`, …).
  Keep the `/tmp -> /dev/shm` block: the SDK writes to `/tmp` and K8s mounts a read-only root
  filesystem. Local path dependencies (see step 1) are copied along with the lock:
  `COPY pyproject.toml uv.lock sentinel-mgmt-sdk.tar.gz /app/`.
- Fix the dependencies that do not support 3.14: `uv lock` fails when one is capped below it.
  Raise its lower bound to the first release supporting 3.14 and re-lock. A dependency with
  compiled code (orjson, aiohttp, lxml, pydantic-core, …) must also publish a
  `cp314-manylinux` wheel, or the Fission packaging fails (see step 8).
- Some dependencies lock fine but break at import time on 3.14, which only the tests reveal:
  protobuf 4.x fails with `TypeError: Metaclasses with custom tp_new are not supported` and must
  move to `>=6.31,<7` (regenerating the `*_pb2.py` files is not needed).

## 4. Require sekoia-automation-sdk 1.29.0

Set `"sekoia-automation-sdk>=1.29.0,<2"` (without the `all` extra, see step 1) and run
`uv lock --upgrade-package sekoia-automation-sdk`. 1.29.0 brings the Fission support and the
performance improvements.

Newer SDKs are more strictly typed: mypy may now flag code that used to pass, e.g.
`self.module.configuration` typed as `dict | BaseModel` (use `cast(dict, ...)`), or the
deprecated `self._data_path` (use `self.data_path`). Relative imports inside the module package
(`from .x import y`) should become absolute (`from <module_package>.x import y`), as in HTTP.

The SDK also breaks code at runtime, which only the tests reveal:

- **Pydantic v1 models.** The SDK validates the module configuration with Pydantic v2's
  `model_validate` and wraps the actions' `run` in `validate_call`, so models still built on
  `pydantic.v1` (`from pydantic.v1 import BaseModel`, or Pydantic 1 itself) fail. Move every model
  of the module to v2:
  - `Optional[X]` / `X | None` fields have no implicit default anymore: add `= None`.
  - `class Config:` becomes `model_config = ConfigDict(...)`. A custom key used by the module
    (e.g. `class Config: query_filter_class = X`) becomes a `ClassVar` attribute of the model.
  - `.dict()` -> `.model_dump()`, `.json()` -> `.model_dump_json()`, `.parse_obj()` ->
    `.model_validate()`, `__fields__` -> `model_fields` (read it on the class, not the instance),
    `@validator` -> `@field_validator`, `@root_validator` -> `@model_validator`.
  - Extra keywords of `Field` (e.g. `Field(secret=True)`) go in `json_schema_extra={"secret": True}`.
  - v2 no longer turns numbers into strings: if the data feeding a `str` field may hold numbers,
    add `model_config = ConfigDict(coerce_numbers_to_str=True)` to keep the v1 behaviour.
  - Don't forget the models defined in the tests.
- **Asset connectors.** `AssetConnector` gained the abstract methods `reset_checkpoint()` and
  `get_mapped_fields()`: a subclass that does not implement them can no longer be instantiated.
  `reset_checkpoint` clears what the connector stores as checkpoint (its context keys and the
  attributes caching them); `get_mapped_fields` returns `{}` unless the connector maps fields.

ruff, now running with `N` (pep8-naming) on code that never saw it, may flag names that cannot
change: models mirroring the camelCase fields of an API (`N815`), or public exception classes
not ending in `Error` (`N818`). Ignore these rules in `[tool.ruff.lint]` with a comment saying
why, instead of renaming. mypy flags the libraries shipping no type information
(`Cannot find implementation or library stub`): when no `types-*` stub package exists, add them
to a second `ignore_missing_imports` override, with a comment.

## 5. Update `main.py`

Move the body of the `if __name__ == "__main__":` block into `main()`, add `fission_main()`, and
keep the `__main__` guard so the Docker entry point still works:

```python
def main() -> None:
    module = Module()

    module.register(SomeAction, "some_action")
    ...

    module.run()


def fission_main() -> str:
    main()
    return "ok"


if __name__ == "__main__":
    main()
```

Do not change the registrations. Keep any code that ran at import time where it is, unless it
belongs in `main()` (e.g. setup that should not happen when tests import the file).

## 6. Declare Fission support in `manifest.json`

Add, at the end of the manifest:

```json
  "fission": {
    "python-version": [
      "3.14"
    ]
  }
```

`package-fission.sh` removes the botocore models of every AWS service except S3/STS/SSO from the
archive. If the module calls any other AWS service through boto3/aiobotocore (search for
`boto3.client(`, `boto3.resource(`, `session.client(`, `create_client(`), add
`"prune-botocore-data": false` to the `fission` object.

## 7. Bump the version and update the changelog

Porting to Fission is a feature: bump the **minor** version (`1.4.2` -> `1.5.0`) in both
`manifest.json` and `[project].version` of `pyproject.toml`, then `uv lock` again so
`uv.lock` records it.

The changelog entries are already under `## Unreleased`, one or more per commit (see
[Changelog](#changelog)). Release them: add the version heading, with today's date, right
below `## Unreleased`, which stays empty at the top:

```markdown
## Unreleased

## 1.5.0 - YYYY-MM-DD

### Added

- Add support for Fission execution engine.

### Changed

- Migrate module packaging from Poetry to uv (with ruff and mypy).
- Upgrade to Python 3.14.
- Remove unused dependencies.
- Declare the dependencies imported directly by the module.
- Upgrade sekoia-automation-sdk to 1.29.0.

### Fixed

- Fix the code style issues reported by ruff.
```

Use the heading style already in the file (`## 1.5.0 - date`, `## [1.5.0] - date`, or even
`## date - 1.5.0`).

## 8. Validate

All must pass before calling the port done:

```sh
uv sync --frozen
uv run ruff format .
uv run ruff check .
uv run mypy .
uv run pytest tests/
python -c "import json; json.load(open('manifest.json'))"
```

Then build the Fission archive, which checks that every dependency has a wheel for the Fission
environment and that the sources compile for 3.14 (`$SCRATCH` being a scratch directory, from the
repository root):

```sh
rm -rf <Module>/htmlcov
.github/scripts/package-fission.sh <Module> "$SCRATCH/fission"
```

(`htmlcov/`, written by the tests' coverage report, is not excluded by the script and would end
up in a local archive. A warning about dependency files that could not be byte-compiled is
expected: the SDK ships cookiecutter templates.)

Running `ruff format` on a Poetry-era module usually reformats many files: that is expected,
but keep it in its own commit so the functional changes stay reviewable.

## Changelog

Every commit but the version bump adds its own entries to `CHANGELOG.md`, under
`## Unreleased`, in the `### Added`, `### Changed` or `### Fixed` subsection (created if missing,
kept in that order). This way each commit is self-contained, and the version bump only adds the
version heading. Only list what actually changed: no "Migrate … to uv" line if the module
already used uv, no ruff line if `ruff` changed nothing.

## Commits

One branch and pull request per module. Name the pull request `<Module>: Add support for Fission`,
`<Module>` being the module directory name as is (e.g. `ElasticSearch: Add support for Fission`).

A readable history, as for HTTP, each commit with its changelog entries:

1. `chore(<module>): Migrate from Poetry to uv` (pyproject, mise.toml, Dockerfile, lock, removal
   of poetry.lock). Changed: `Migrate module packaging from Poetry to uv (with ruff and mypy).`
   and `Upgrade to Python 3.14.`
2. `chore(<module>): Remove unused dependencies` (pyproject, uv.lock, unused imports). Changed:
   `Remove unused dependencies.`, plus `Declare the dependencies imported directly by the
   module.` if the commit declares any (only one of the two lines if it only removes or only
   declares).
3. One commit per fix the tests need on Python 3.14 and the new SDK (see steps 3 and 4), e.g.
   `fix(<module>): Upgrade protobuf to 6.x` (Changed), `fix(<module>): Use Pydantic v2 models`
   (Fixed), `fix(<module>): Implement the abstract methods of the asset connector` (Fixed). Each
   entry says why, e.g. `…, as required by sekoia-automation-sdk 1.29.0.`
4. `style(<module>): Fix ruff errors` (if ruff changed anything). Fixed:
   `Fix the code style issues reported by ruff.`
5. `fix(<module>): Make Mypy happy` (if needed). Fixed: `Update typing to make Mypy happy.`
6. `feat(<module>): Add support for Fission` (SDK bump, main.py, manifest.json). Added:
   `Add support for Fission execution engine.` Changed: `Upgrade sekoia-automation-sdk to 1.29.0.`
7. `chore(<module>): Bump version to X.Y.0` (manifest, pyproject, uv.lock, CHANGELOG): adds the
   version heading only.
