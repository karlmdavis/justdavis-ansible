#!/bin/bash

##
# Applies the playbook to the local machine, as a Mac, twice: once to apply it, and once more to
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
    --limit=macs \
    --extra-vars "{is_test: true}" \
    "$@"
}

echo "Applying the play..."
runPlay "$@"

# `ansible-playbook` has no option to fail when a run changes something, so the second run's summary is
# checked instead: after its `PLAY RECAP` line there is one line per host, each of which has to report
# that nothing changed.
echo "Applying the play again, to verify that it is idempotent..."
secondRunLog="$(mktemp)"
runPlay "$@" | tee "${secondRunLog}"
recap="$(sed -n '/^PLAY RECAP/,$p' "${secondRunLog}")"
if [ -z "${recap}" ]; then
  echo "The second run printed no summary, so it can't be checked." >&2
  exit 1
fi
if echo "${recap}" | grep -E -q '(changed|unreachable|failed)=[1-9]'; then
  echo "The second run was not idempotent: see the tasks marked 'changed', above." >&2
  exit 1
fi
echo "The second run changed nothing."
