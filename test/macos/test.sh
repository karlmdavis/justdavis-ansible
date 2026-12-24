#!/bin/bash

##
# Applies the playbook to the local machine, as a Mac, and checks the result:
#
# 1. Checks that the machine isn't already configured the way the test will ask for.
# 2. Applies the playbook.
# 3. Applies it again, and fails unless that second run changed nothing.
# 4. Checks, independently of Ansible, that the machine ended up configured as asked.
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
# Any options given are passed on to both runs of `ansible-playbook`. Ones that stop it from applying
# everything (`--check`, `--tags`, or overriding the test's settings) make the final checks fail, as they
# should.
#
# Because of step 1, this fails if it is run a second time on the same machine.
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
# * The power settings are ones that a virtual machine reports, and that are harmless to change. There
#   are two, so that the role's loop over them runs more than once, and one value has two digits, so that
#   matching `1` where `13` was asked for would be noticed. Each name lines up with its value.
testTimezone="America/New_York"
testPowerSettings=(displaysleep disksleep)
testPowerValues=(7 13)

# Without this, Ansible only warns about an inventory that it can't read, and then runs against nothing.
export ANSIBLE_INVENTORY_UNPARSED_FAILED=true

# The summary check below reads Ansible's output, which colour codes would break up.
export ANSIBLE_NOCOLOR=true
export ANSIBLE_FORCE_COLOR=false

# The power settings, as the YAML mapping that the role takes them in.
powerSettingsYaml=""
for index in "${!testPowerSettings[@]}"; do
  powerSettingsYaml="${powerSettingsYaml}${testPowerSettings[${index}]}: ${testPowerValues[${index}]}, "
done

# `is_test` makes roles use their test values wherever they would otherwise need a secret from the vault.
runPlaybook() {
  uv run ansible-playbook site.yml \
    --inventory-file=test/macos/hosts.yml \
    --limit="${testHost}" \
    --extra-vars "{is_test: true}" \
    --extra-vars "{base_timezone: ${testTimezone}}" \
    --extra-vars "{base_darwin_power_settings: {${powerSettingsYaml}}}" \
    "$@"
}

# Reads the machine's current configuration directly, without going through Ansible.
currentName() {
  /usr/sbin/scutil --get "$1" 2>&1 || true
}
currentTimezone() {
  /usr/bin/readlink /etc/localtime | sed 's|^.*/zoneinfo/||'
}
currentPowerValue() {
  /usr/bin/pmset -g | awk -v setting="$1" '$1 == setting { print $2 }'
}

# If the machine already had these settings, the checks at the end would pass whether or not the playbook
# did anything. Hosted runners start out different today, but a new runner image might not.
echo "Checking that the machine isn't already configured as the test will ask..."
alreadySet=""
for name in ComputerName LocalHostName HostName; do
  if [ "$(currentName "${name}")" = "${testHost}" ]; then
    alreadySet="${alreadySet}  ${name}"$'\n'
  fi
done
if [ "$(currentTimezone)" = "${testTimezone}" ]; then
  alreadySet="${alreadySet}  the timezone"$'\n'
fi
for index in "${!testPowerSettings[@]}"; do
  if [ "$(currentPowerValue "${testPowerSettings[${index}]}")" = "${testPowerValues[${index}]}" ]; then
    alreadySet="${alreadySet}  the '${testPowerSettings[${index}]}' power setting"$'\n'
  fi
done
if [ -n "${alreadySet}" ]; then
  echo "These already have the values that the test asks for, so it couldn't tell if they were set:" >&2
  printf '%s' "${alreadySet}" >&2
  echo "Choose different test values at the top of this script." >&2
  exit 1
fi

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
# The clean lines are counted, and have to equal the total: that way, anything going wrong with the
# matching itself counts as a failure, and not as there being nothing to complain about.
hostLineCount="$(grep -c . <<< "${hostLines}")"
cleanLineCount="$(grep -E -c "${cleanLine}" <<< "${hostLines}" || true)"
if ! [[ "${hostLineCount}" =~ ^[1-9][0-9]*$ ]] || [ "${cleanLineCount}" != "${hostLineCount}" ]; then
  grep -E -v "${cleanLine}" <<< "${hostLines}" >&2 || true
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
  check "${name}" "${testHost}" "$(currentName "${name}")"
done
check "the timezone" "${testTimezone}" "$(currentTimezone)"
for index in "${!testPowerSettings[@]}"; do
  check "the '${testPowerSettings[${index}]}' power setting" "${testPowerValues[${index}]}" \
    "$(currentPowerValue "${testPowerSettings[${index}]}")"
done
if [ "${failures}" -gt 0 ]; then
  echo "The machine is not configured as the playbook was asked to configure it." >&2
  exit 1
fi
echo "The machine is configured as asked."
