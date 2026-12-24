# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is an Ansible-based infrastructure management repository for the Davis family systems (`justdavis.com`). It automates the setup and configuration of home network servers and workstations, with support for testing changes in temporary cloud VMs.

### Project Goals
- Balance self-hosting fun projects and cost savings vs SaaS subscriptions
- Minimize home lab maintenance burden and time investment
- Experiment with LLM/Claude Code strategies for infrastructure management
- Maintain reliability through comprehensive testing

## Key Architecture Components

### Main Server: Eddings
The primary server (`eddings.justdavis.com`) hosts multiple services including:
- DNS server (BIND)
- Apache web server with SSL/TLS (Let's Encrypt)
- Kerberos authentication server 
- LDAP directory server
- File server (Samba)
- Mail server (Postfix/Dovecot)
- PostgreSQL database
- Media services (Jellyfin, *arr suite)
- Docker containerized applications
- ZFS storage pool management

### Role-Based Architecture
The codebase uses Ansible roles in `/roles/` for modular configuration:
- `base`: Common system configuration for all hosts, split by platform (`tasks/linux.yml`, `tasks/darwin.yml`)
- `auth_client`: Authentication client setup (SSSD, LDAP)
- `eddings_networking`: Network configuration specific to main server
- `workstation_apps`: Desktop application setup
- `user_karl`: User account configuration
- Service-specific roles: `apache`, `dns_server`, `mail_server`, etc.

## Essential Commands

### Running Playbooks

#### Production Deployment
```bash
# Deploy to all production systems
./ansible-playbook-wrapper site.yml

# Deploy to specific host only
./ansible-playbook-wrapper site.yml --limit=eddings.justdavis.com
```

#### Linting
```bash
./test/lint.sh
```

#### Testing in AWS
```bash
# Full test cycle: provision, configure, test, teardown
./test/test.sh -c true -t true

# Configure only (skip teardown for debugging)
./test/test.sh -c true -t false

# Teardown only
./test/test.sh -c false -t true

# SSH into test instances (interactive)
ssh ubuntu@$(sed -n 's/^eddings.justdavis.com *ansible_host=\([^ ]*\).*/\1/p' test/hosts-test)

# One-shot SSH commands for troubleshooting
ssh ubuntu@$(sed -n 's/^eddings.justdavis.com *ansible_host=\([^ ]*\).*/\1/p' test/hosts-test) "command_here"
```

### Environment Requirements
- Python dependencies managed via `uv` - if you encounter errors about `ansible`, `black`, or related
  commands not being found, tell the user to run the development environment setup steps from the README
- AWS credentials configured in `~/.aws/credentials` with `[justdavis]` profile
- Vault password in `vault.password` file (contact karl@madriverdevelopment.com)
- SSH keys loaded for EC2 access when testing
- Dependency lockfile (`uv.lock`) and configuration (`pyproject.toml`) committed to git; virtual
  environment (`.venv/`) is gitignored

### Python Environment Management - CRITICAL

**NEVER modify the global/system Python environment.** This includes:
- **NEVER** run `pip install` or `pip3 install` without `uv run` prefix
- **NEVER** run `python -m pip install` or `python3 -m pip install` outside of uv
- **NEVER** install packages to user site-packages (`pip install --user`)

**ALWAYS use uv-managed environments:**
- Add dependencies to `pyproject.toml`
- Run `uv sync` to update the lockfile and `.venv`
- Use `uv run <command>` or activate `.venv` to run Python tools

**If you discover a missing dependency:**
1. Add it to `pyproject.toml` dependencies list
2. Run `uv lock` to update the lockfile
3. Run `uv sync` to install it in `.venv`
4. Commit both `pyproject.toml` and `uv.lock` changes

This ensures reproducible environments and prevents polluting the system Python installation.

## Configuration Management

### Inventory Structure
- `hosts`: Production inventory with eddings server, plus the `workstations` and `macs` groups
- `test/hosts-test`: Generated dynamically for AWS test instances
- `test/macos/hosts.yml`: The one-host inventory for the macOS test, which targets the machine it runs on
- `group_vars/all/`: Variables shared across all hosts
- `host_vars/`: Host-specific variable overrides

### Logging
All Ansible runs are automatically logged to `logs/` with timestamps. The `ansible-playbook-wrapper` script manages log rotation and naming.

### Testing Strategy
The repository supports a dual-environment approach:
1. **Production**: Direct deployment to physical home network systems
2. **Testing**: Temporary AWS EC2 instances with isolated domain testing

The AWS-based testing infrastructure is critical - it provisions ephemeral systems, runs playbooks, verifies results, and tears down resources. While the implementation may seem "janky," it has proven to be an incredible investment in reliability and confidence.

Use the `is_test` variable to conditionally skip network configurations incompatible with cloud environments.

The AWS tests only cover the Linux hosts. The Macs are covered by the `Test macOS` workflow
(`.github/workflows/test-macos.yml`), which runs `test/macos/test.sh` on a hosted macOS runner: it applies
the playbook to the runner, applies it again to check that nothing changes, and then checks the runner's
configuration directly. It has no vault access, so nothing applied to the Macs may need a vault secret
when `is_test` is set. Don't run that script on a machine you care about: it reconfigures it.

## Development Workflow

### Branch Strategy
- Create feature branches for changes and submit pull requests
- Branch names should be descriptive (e.g., `add-immich-role`, `fix-postgresql-config`)
- Tests must pass before creating a pull request
- Each PR should have a clear overall purpose/goal
- Group related changes together in logical PRs

### Critical PR Workflow Order
**ALWAYS follow this exact sequence when creating pull requests:**

1. **Create branch FIRST** (before making any changes):
   ```bash
   git checkout -b descriptive-branch-name
   ```

2. **Make changes and commit to the feature branch**:
   ```bash
   # Make your changes
   git add .
   git commit -m "Your commit message"
   ```

3. **Push the feature branch**:
   ```bash
   git push -u origin descriptive-branch-name
   ```

4. **Create PR from the feature branch**:
   ```bash
   gh pr create --title "PR Title" --body "PR Description"
   ```

**NEVER:**
- Commit changes to main/master branch first
- Create branches after committing changes
- Push to main branch when intending to create a PR

### Useful Git Commands
```bash
# List all untracked and changed files (including individual files in new directories)
git status --untracked-files=all

# Compare vault changes with colored diff (for manual execution only)
(git show HEAD:group_vars/all/vault.yml | ansible-vault view - > /tmp/vault-old.yml && ansible-vault view group_vars/all/vault.yml > /tmp/vault-new.yml && diff -u --color=auto /tmp/vault-old.yml /tmp/vault-new.yml || true) && rm -f /tmp/vault-old.yml /tmp/vault-new.yml
```

### Security Guidelines
- **NEVER** run `ansible-vault view` or decrypt vault files yourself
- **NEVER** attempt to view plaintext secrets from vault files
- If you need information about vault contents, ask the user to check manually
- The user will run vault commands themselves and share relevant information as needed

### Cross-Platform Compatibility
- All scripts and playbooks must work on both macOS and Linux
- Avoid newer Bash features that may not be available on macOS
- Prevent "works on my machine" issues by avoiding local path dependencies
- Test on the actual deployment platform when possible

### File Formatting Standards

- Always ensure files end with a single trailing newline character.
- This follows POSIX standards and prevents Git warnings about "No newline at end of file".
- Avoid unnecessary trailing whitespace on lines (spaces/tabs at end of lines).
- Use symbolic file permissions (e.g., `u=rwx,g=rx,o=rx`) instead of octal modes (e.g., `0755`) in Ansible tasks for better readability.
- **Avoid trailing line comments** in YAML files - they're difficult to keep properly formatted/aligned. Instead, place comments on the line above the item they describe.
- **Ansible handler names should always be Title Cased** (e.g., `Restart Apache`, `Reload Nginx`) for consistency and readability.
- **Ansible YAML files should be line wrapped at 110 characters** whenever it doesn't require extreme formatting hacks. This applies to both code and comments for better readability.
- **In Markdown files, always end list items that are just text with periods** for consistency and proper punctuation.
- **In Markdown files, always leave a blank line preceding the start of a list** to improve readability and visual separation.
- **Comments should end with a period** for proper punctuation and consistency.

### Linting

- `./test/lint.sh` runs yamllint, ansible-lint and shellcheck. The `Lint` workflow runs it on every pull
  request and on every push to `main`.
- It only covers the files listed in that script, because most of the project does not pass the linters
  yet.
- A new YAML file or shell script must be added to one of the lists: the script fails if a branch adds one
  that isn't listed. Add an existing file once you have cleaned it up.
- Don't add a file to the lists with its findings suppressed: fix the findings.
- `shellcheck` is not installed by `uv`. Install it separately (`brew install shellcheck`).

### AWS Usage
- AWS is used primarily for testing infrastructure, not production services
- Keep AWS costs minimal by ensuring test teardown works properly
- Test instances should be ephemeral and automatically cleaned up

### Supporting More Than One Platform

The aim is to keep the platforms in step. Configuration that is meant to match on Linux and macOS drifts
apart quietly once it lives in two places, and nobody enjoys auditing for that.

- **Share by default.** A role's name says what it does, not which platform it is for: don't create
  `mac_*` or `linux_*` twins. A role that both platforms need goes in the `Apply Common Configuration`
  play, which targets every host.
- **Keep what is shared together, however little of it there is.** A setting that both platforms have is
  one task, driven by one variable, in the role's main task list. `base` sets the host name and the
  timezone this way, even though the rest of it is platform-specific.
- **Let how much differs decide the shape of the rest.**
  - Where a few tasks differ, confine the difference to a variable whose default depends on the platform,
    an `ansible_system` condition, or a small per-platform task file.
  - Where a whole area only exists on one platform, give it its own task file (`tasks/linux.yml`,
    `tasks/darwin.yml`), imported from `tasks/main.yml` under one condition. `base` does this for its
    Linux-only tasks (apt packages, ufw, systemd) and its Mac-only ones (power settings).
- **Plays decide which hosts get a role at all.** Roles that only exist on one platform belong in a play
  for that platform:
  `Apply Linux Configuration` (which targets `all:!macs`).
- **Escalation works the same on both.** Macs are reached as `localuser`, an admin account with
  passwordless sudo, as the Linux hosts are, and plays escalate to root by default. A task that must not
  run as root (anything involving Homebrew, or files in a user's home) sets `become_user`. The account
  that people and agents actually work as (`karl`) keeps password-protected sudo.
- **Don't assume a Mac is a server.** Some are laptops. Anything that only suits an always-on machine
  (power settings, for example) is opt-in through host variables, not a default.

## Important Notes

- Eddings server must be included in most playbook runs due to VPN client dependencies
- Network configuration is skipped during AWS testing via `when: not is_test` conditions
- External roles are installed to `roles_external/` and managed via `install_roles.yml`
- Vault-encrypted files contain sensitive data (passwords, keys, certificates)
