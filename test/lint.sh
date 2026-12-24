#!/bin/bash

##
# Lints the project's files: YAML style, Ansible best practices, and shell scripts.
#
# Most of the project does not pass the linters yet, so only the files listed below are checked. The aim
# is for the lists to grow until each can be replaced by a directory:
#
# * A new YAML file or shell script has to be added to a list: this script fails if one isn't.
# * An existing file should be added once it has been cleaned up.
#
# Besides the project's own dependencies, this needs `shellcheck`, which `uv` doesn't provide: install it
# with `brew install shellcheck` or `apt install shellcheck`. GitHub's Linux runners already have it.
#
# Usage:
#
#     $ ./test/lint.sh
#
# New files are found by comparing with `origin/main`: only committed files count. Set `LINT_BASE_REF`
# to compare with something else, as the `Lint` workflow does.
##

set -e
set -o pipefail

# Calculate the directory that this script is in, and run from the root of the repo.
scriptDirectory="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "${scriptDirectory}/.."

# Files checked by both yamllint and ansible-lint.
#
# Two things to know before adding a file here:
#
# * ansible-lint works out what a file is from its path (`roles/*/tasks/`, `roles/*/defaults/`, and so
#   on). A file somewhere that it doesn't recognize only gets its YAML rules, without any sign of that.
# * ansible-lint follows a task file's imports, and a playbook's roles, and lints those too. A file that
#   pulls in files which aren't clean yet has to go in the next list instead.
ansibleFiles=(
  roles/base/defaults/main.yml
  roles/base/tasks/darwin.yml
)

# Files checked by yamllint only: YAML that isn't for Ansible, variable and inventory files, and the
# Ansible files that can't be in the list above yet.
#
# * `roles/base/tasks/main.yml` imports `linux.yml`, which imports the Linux task files (`config.yml`,
#   `sensors.yml` and `test.yml`), which aren't clean. Move both up once those are.
# * `site.yml` pulls in every role.
yamlFiles=(
  .ansible-lint
  .yamllint
  .github/workflows/lint.yml
  .github/workflows/test-macos.yml
  group_vars/macs/main.yml
  host_vars/wilson.karlanderica.justdavis.com/main.yml
  roles/base/tasks/linux.yml
  roles/base/tasks/main.yml
  site.yml
  test/macos/hosts.yml
)

# Shell scripts: checked by shellcheck.
shellFiles=(
  test/lint.sh
  test/macos/test.sh
)

# New files that can't be linted at all, each with its reason. This is for files that only look like
# YAML or shell, such as a Jinja template named `something.sh`: not for files with findings to fix.
exemptFiles=(
)

if ! command -v shellcheck > /dev/null; then
  echo "shellcheck is not installed: see the top of this script." >&2
  exit 1
fi

# Every YAML file and shell script that this branch adds has to be in one of the lists above. Without
# this, a new file that nobody remembered to list would simply never be linted.
baseRef="${LINT_BASE_REF:-origin/main}"
if ! git rev-parse --verify --quiet "${baseRef}" > /dev/null; then
  echo "Can't find '${baseRef}' to compare with, so can't tell which files are new." >&2
  echo "Fetch it, or set LINT_BASE_REF to the branch that this one will be merged into." >&2
  exit 1
fi
echo "Checking that files added since ${baseRef} are listed..."
listedFiles="$(printf '%s\n' "${ansibleFiles[@]}" "${yamlFiles[@]}" "${shellFiles[@]}" "${exemptFiles[@]}")"
# Renames are reported as an added file, so that renaming a file doesn't get it past this, and paths
# are printed as they are, so that unusual ones can still be matched against the lists.
addedFiles="$(git -c core.quotePath=false diff --no-renames --name-only --diff-filter=A \
  "${baseRef}...HEAD" -- '*.yml' '*.yaml' '*.sh')"
unlistedFiles=""
while IFS= read -r addedFile; do
  if [ -n "${addedFile}" ] && ! grep -F -x -q -e "${addedFile}" <<< "${listedFiles}"; then
    unlistedFiles="${unlistedFiles}  ${addedFile}"$'\n'
  fi
done <<< "${addedFiles}"
if [ -n "${unlistedFiles}" ]; then
  echo "These new files aren't in any of the lists in test/lint.sh:" >&2
  printf '%s' "${unlistedFiles}" >&2
  exit 1
fi

echo "Running yamllint..."
uv run yamllint --strict "${ansibleFiles[@]}" "${yamlFiles[@]}"

echo "Running ansible-lint..."
uv run ansible-lint "${ansibleFiles[@]}"

echo "Running shellcheck..."
shellcheck "${shellFiles[@]}"

echo "All lint checks passed."
