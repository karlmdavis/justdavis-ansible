# `user_karl` Role

This Ansible role configures user accounts with development tools, sudo access, and dotfiles management.
The actual username it gets applied for is configurable to allow it to be used for aliases, e.g. agents.

## Features

- Creates user home directories via LDAP integration (Linux)
- Makes Homebrew available, through the `homebrew` role
- Sets up chezmoi for dotfiles management and deployment
- Configures sudo access: passwordless by default, or with a password (Linux)
- Supports macOS, where it configures the existing account that Ansible connects as
- Multi-user support with variable-driven configuration

## Dotfiles Integration

The role integrates with the `karlmdavis` dotfiles repository:

- Automatically initializes chezmoi with "personal" system type.
- Applies full dotfile configuration including zellij, bash, vim, etc.
- Works seamlessly across multiple users and systems.

## Requirements

- On Linux: LDAP/Kerberos integration (user must exist in directory).
- On macOS: Homebrew already installed, and `user_karl_target_user` set to the connecting user.
- Internet access for Homebrew and chezmoi installation.
- Target user's dotfiles repository (currently: `karlmdavis`).

## Variables

### Configuration Variables (Override in host_vars)

- `user_karl_target_user`: Target username (default: `karl`).
- `user_karl_sudo_nopasswd`: Whether sudo works without a password, on Linux (default: `true`).

- `user_karl_apply_dotfiles`: Whether to run `chezmoi apply` (default: `true`).

Note: Home directory is automatically built as `/home/<username>` (`/Users/<username>` on macOS).

Which SSH keys the account accepts is managed by the `ssh_access` role, not by this one.

## Usage

### Default Usage (`karl` user)

```yaml
- name: Configure karl user
  hosts: all
  tasks:
    - name: Apply user_karl role
      ansible.builtin.import_role:
        name: user_karl
```

### Alter-Ego Usage (`karl_bot` user)

In `host_vars/hostname/main.yml`:

```yaml
# Configure role for `karl_bot` user.
user_karl_target_user: karl_bot
# Agents work as this account, so its sudo needs a password.
user_karl_sudo_nopasswd: false
```

## Role Tasks

The role performs these configuration tasks:

1. **Home Directory**: Creates `/home/<username>` if it doesn't exist
2. **SSH Setup**: Creates `.ssh` directory with proper permissions
3. **Sudo Access**: Configures passwordless sudo via `/etc/sudoers.d/` and adds user to sudo group
4. **Homebrew Installation**: Installs Homebrew package manager for Linux
5. **Shell Configuration**: Configures Homebrew path in system-wide `/etc/profile.d/homebrew.sh`
6. **Chezmoi Setup**: Installs chezmoi via Homebrew and initializes with karlmdavis dotfiles
7. **Dotfiles Deployment**: Applies full dotfiles configuration including zellij, bash, vim, etc.

## Security Considerations

- Passwordless sudo is configured by default for development convenience; turn it off for accounts that
    agents work as
- Home directory and SSH directory use appropriate ownership and modes
- All configurations are validated where possible (e.g., sudoers syntax checking)

## Dependencies

- Target user must exist in LDAP directory
- Internet access required for Homebrew installation and dotfiles repository access
- Sufficient disk space for development tools and cached packages
