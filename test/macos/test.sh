#!/bin/bash

##
# Applies the playbook to the local machine, as a Mac, and checks the result:
#
# 1. Applies the playbook.
# 2. Applies it again, and fails unless that second run changed nothing.
# 3. Checks, independently of Ansible, that the machine ended up configured as asked.
#
# This is meant for disposable machines, such as the hosted runners that the `Test macOS` GitHub Actions
# workflow (`.github/workflows/test-macos.yml`) uses: it really does reconfigure the Mac that it runs on.
#
# It needs:
#
# * `sudo` to work without a password, as the playbook escalates and nothing here supplies one.
# * The Ansible vault to be out of the way, as that workflow arranges, or the real `vault.password`.
#
# Usage:
#
#     $ ./test/macos/test.sh [ansible-playbook options...]
#
# Any options given are passed on to both runs of `ansible-playbook`.
##

set -e
set -o pipefail

# Calculate the directory that this script is in, and run from the root of the repo.
scriptDirectory="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "${scriptDirectory}/../.."

# The host in `test/macos/hosts.yml` that stands for this machine.
testHost="ci-mac"

# The settings that the checks at the end look for. They are given to the playbook from here, and not
# from the inventory, so that what is asked for and what is checked can't drift apart.
#
# * The timezone is one other than the role's default, so that there is something to change.
# * The power setting is one that a virtual machine reports, and that is harmless to change.
testTimezone="America/New_York"
testPowerSetting="displaysleep"
testPowerValue="7"

# Without this, Ansible only warns about an inventory that it can't read, and then runs against nothing.
export ANSIBLE_INVENTORY_UNPARSED_FAILED=true

# `is_test` makes roles use their test values wherever they would otherwise need a secret from the vault.
runPlaybook() {
  uv run ansible-playbook site.yml \
    --inventory-file=test/macos/hosts.yml \
    --limit="${testHost}" \
    --extra-vars "{is_test: true}" \
    --extra-vars "{base_timezone: ${testTimezone}}" \
    --extra-vars "{base_darwin_power_settings: {${testPowerSetting}: ${testPowerValue}}}" \
    "$@"
}

secondRunLog="$(mktemp)"
trap 'rm -f "${secondRunLog}"' EXIT

echo "Applying the playbook..."
if ! runPlaybook "$@"; then
  echo "The first run of the playbook failed." >&2
  exit 1
fi

echo "Applying the playbook again, to verify that it is idempotent..."
if ! runPlaybook "$@" | tee "${secondRunLog}"; then
  echo "The second run of the playbook failed." >&2
  exit 1
fi

# `ansible-playbook` has no option to fail when a run changes something, so the second run's summary is
# checked instead. After the `PLAY RECAP` line there is one line of counts per host, followed by the
# timing output of the profile callbacks that `ansible.cfg` enables.
#
# The check is that there is at least one host line, and that every one of them reports that tasks ran and
# that none changed, failed, was rescued, or had its failure ignored. Requiring host lines matters: a run
# that matched no hosts at all prints a recap with none, and would otherwise pass having tested nothing.
#
# One thing this can't see: a task marked `changed_when: false` never counts as a change, whatever it
# does.
hostLines="$(sed -n '/^PLAY RECAP/,$p' "${secondRunLog}" | grep -E ':[[:space:]]+ok=[0-9]+' || true)"
if [ -z "${hostLines}" ]; then
  echo "The second run's summary lists no hosts, so nothing was tested." >&2
  exit 1
fi
cleanLine='ok=[1-9][0-9]*[[:space:]]+changed=0[[:space:]]+unreachable=0[[:space:]]+failed=0[[:space:]]'
cleanLine="${cleanLine}"'.*rescued=0[[:space:]]+ignored=0[[:space:]]*$'
if grep -E -v "${cleanLine}" <<< "${hostLines}" >&2; then
  echo "The second run was not idempotent: the summary lines above are not clean." >&2
  exit 1
fi
echo "The second run changed nothing."

# These checks look at the machine itself, and not at what Ansible reported. They catch the case that the
# checks above can't: the Mac tasks being skipped altogether, which looks just like their having nothing
# to do.
echo "Checking the machine's configuration..."
failures=0
check() {
  local description="$1" expected="$2" actual="$3"
  if [ "${actual}" = "${expected}" ]; then
    echo "  ok: ${description} is '${actual}'."
  else
    echo "  FAILED: ${description} is '${actual}', but should be '${expected}'." >&2
    failures=$((failures + 1))
  fi
}
for name in ComputerName LocalHostName HostName; do
  check "${name}" "${testHost}" "$(/usr/sbin/scutil --get "${name}" 2>&1 || true)"
done
check "the timezone" "${testTimezone}" "$(/usr/bin/readlink /etc/localtime | sed 's|^.*/zoneinfo/||')"
check "the '${testPowerSetting}' power setting" "${testPowerValue}" \
  "$(/usr/bin/pmset -g | awk -v setting="${testPowerSetting}" '$1 == setting { print $2 }')"
if [ "${failures}" -gt 0 ]; then
  echo "The machine is not configured as the playbook was asked to configure it." >&2
  exit 1
fi
echo "The machine is configured as asked."
