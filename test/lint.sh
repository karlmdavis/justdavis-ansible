#!/bin/bash

##
# Lints the project's files: YAML style, Ansible best practices, and shell scripts.
#
# Linting was added long after most of this project was written, so it only covers the files listed
# below: a start, not the whole project. When you add a file, or clean up an existing one, add it to the
# right list here. The aim is for every list to grow until it can be replaced by a directory.
#
# Usage:
#
#     $ ./test/lint.sh
##

set -e
set -o pipefail

# Calculate the directory that this script is in, and run from the root of the repo.
scriptDirectory="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "${scriptDirectory}/.."

# YAML files that are Ansible content: checked by both yamllint and ansible-lint.
ansibleFiles=(
  roles/base/tasks/darwin.yml
)

# Other YAML files: checked by yamllint only.
#
# `roles/base/tasks/main.yml` is here, and not above, because ansible-lint follows a task file's imports:
# linting it would also lint the Linux task files that it imports, which haven't been cleaned up yet.
# Move it up once they have been.
yamlFiles=(
  roles/base/tasks/main.yml
  .ansible-lint
  .yamllint
  .github/workflows/lint.yml
  .github/workflows/test-macos.yml
  group_vars/macs/main.yml
  host_vars/wilson.karlanderica.justdavis.com/main.yml
  test/macos/hosts.yml
)

# Shell scripts: checked by shellcheck.
shellFiles=(
  test/lint.sh
  test/macos/test.sh
)

echo "Running yamllint..."
uv run yamllint --strict "${ansibleFiles[@]}" "${yamlFiles[@]}"

echo "Running ansible-lint..."
uv run ansible-lint "${ansibleFiles[@]}"

echo "Running shellcheck..."
shellcheck "${shellFiles[@]}"

echo "All lint checks passed."
