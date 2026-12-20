# `ssh_access` Role

This role is the only thing that manages `~/.ssh/authorized_keys` on the hosts it runs against.
It enforces an exact set of keys for each managed account: a key that isn't listed is removed.

## Access Model

| Whose key | Which accounts accept it |
| --- | --- |
| Karl's personal devices (`ssh_keys_personal`). | Every managed account on every host. |
| An `admin` account on a host. | Every `admin` and `standard` account on that same host. |
| A `standard` account on a host. | The `standard` accounts on that same host. |
| An account's `extra_keys` (for example, a deploy key). | That account only. |

Nothing but the personal devices can log in from one host to another.

A `personal` account is Karl's own account on one of those personal devices (his workstation).
It accepts only the personal keys, and its key is one of them, so the role doesn't create one for it.

The keys of the personal devices are listed in `group_vars/all/main.yml`.
Each managed account gets a key of its own at `~/.ssh/id_ed25519`, labelled `<user>@<host>`.
The role creates it if it's missing, never replaces one that exists, and reads its public half from the
  host, so those public keys aren't kept in this repository.

## Variables

- `ssh_access_accounts`: the accounts to manage on a host.
    Each has a `user`, a `kind` (`admin`, `standard` or `personal`), and optionally `extra_keys`.
    The default in `group_vars/all/main.yml` is the account that Ansible connects as (`admin`) and `karl`
      (`standard`); a host overrides it in its `host_vars`.
- `ssh_access_personal_keys`: the keys every managed account accepts (default: `ssh_keys_personal`).
- `ssh_access_additional_keys`: further keys every managed account on the host accepts.
    Empty in production.
    In tests it holds the key that Ansible connects with.
- `ssh_access_test_logins`: whether to try the logins between accounts (default: only in tests).

## Adding or Retiring a Key

- A new personal device: add its public key to `ssh_keys_personal`, labelled `<user>@<specific-device>`
    (`karl-termius` is the user for a key that the Termius app holds), and run the playbook.
- A retired device: remove its line and run the playbook.
- An account that isn't in a host's `ssh_access_accounts` is left alone.

## Safety

- The role refuses to run with an empty list of personal keys, because that would lock every account.
- Removing the key that Ansible itself connects with locks Ansible out of that host.
    Before removing a personal key, make sure another one still works.
- Preview what a run would remove with `--check --diff`.

## macOS

The role runs on Macs too, from the `Manage SSH Access on Macs` play.
That play covers the Macs in the `macs` group and those in `macs_ssh_access_only`, where nothing else is
  managed.
Remote Login has to be turned on by hand in System Settings; the role doesn't do it.

## Tests

After writing the files, the role reads each one back and compares it with the expected set, on every
  run.
In tests it also tries a login between every pair of accounts and checks that each is allowed or refused
  as the model says.
