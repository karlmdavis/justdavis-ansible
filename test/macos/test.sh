#!/bin/bash

##
# Runs the Mac plays (`Configure Macs` and `Configure Agent Hosts`) against the local machine, twice: once to apply it, and once more to
# verify that a second run changes nothing.
#
# This is meant for disposable machines, such as the hosted runners that the `test-macos` GitHub Actions
# workflow uses: it really does reconfigure the Mac that it runs on.
##

set -e
set -o pipefail

# Calculate the directory that this script is in, and run from the root of the repo.
scriptDirectory="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "${scriptDirectory}/../.."

runPlay() {
  uv run ansible-playbook site.yml \
    --inventory-file=test/macos/hosts.yml \
    --limit=ci-mac \
    --extra-vars "{is_test: true}" \
    "$@"
}

echo "Applying the play..."
runPlay "$@"

echo "Applying the play again, to verify that it is idempotent..."
secondRunLog="$(mktemp)"
runPlay "$@" | tee "${secondRunLog}"
if ! grep -E -q 'changed=0 +unreachable=0 +failed=0' "${secondRunLog}"; then
  echo "The second run was not idempotent: see the tasks marked 'changed', above." >&2
  exit 1
fi
echo "The second run changed nothing."
