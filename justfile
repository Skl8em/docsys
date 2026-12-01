# The project's recipes, run inside its devShell: `nix develop --command just <recipe>`.
# Rendered from the tools template: change it there, then `copier update`.
#
# Add the project's own steps in `project.just`, a file the template never writes or
# updates. After each step below, `just` runs the recipe `project-<step>` if
# project.just defines it: project-setup, project-fix, project-lint,
# project-typecheck, project-test, project-licensing. It may also hold any other recipe.

set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

import? 'project.just'

# List the recipes
default:
    @just --list

# Lock the tools, build the environment, fetch the licence texts
setup: _devshell
    uv add --dev "basedpyright>=1.40" "pytest>=9.1" "ruff>=0.17" "ty>=0.0.95"
    reuse download --all
    @just _hook setup

# The gate: CI runs exactly this
check: _devshell lint typecheck test licensing

# Rewrite what the formatters and linters can fix
fix: _devshell
    uv run --locked ruff format .
    uv run --locked ruff check --fix .
    markdownlint-cli2 --fix
    @just _hook fix

lint: _devshell
    uv run --locked ruff format --check .
    uv run --locked ruff check .
    markdownlint-cli2
    @just _hook lint

# basedpyright and ty, both gates; the second runs even when the first fails
typecheck: _devshell
    status=0; uv run --locked basedpyright || status=$?; uv run --locked ty check || status=$?; exit $status
    @just _hook typecheck

test: _devshell
    uv run --locked pytest
    @just _hook test

licensing: _devshell
    reuse lint
    @just _hook licensing

# Runs `project-<step>` from project.just when the project defines it.
_hook step:
    @recipes=" $(just --summary) "; case "$recipes" in *" project-$1 "*) just "project-$1";; esac

# A tool found elsewhere on the PATH would run at another version than CI's.
_devshell:
    @[ "${TOOLS_DEVSHELL:-}" = 1 ] || { echo "run inside the devShell: nix develop --command just <recipe>" >&2; exit 1; }
