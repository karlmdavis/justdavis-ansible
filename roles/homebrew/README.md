# homebrew

Makes [Homebrew](https://brew.sh/) available, and installs the taps, formulae and casks listed for a host.

This role is for packages that only one host (or group of hosts) needs.
The tools that Karl wants on every machine he logs into are installed by his dotfiles instead, which the
`user_karl` role applies.

## Platforms

* **Linux**: installs Homebrew, to `/home/linuxbrew/.linuxbrew`, and adds it to every user's login shell.
* **macOS**: requires that Homebrew has already been installed by hand, as its installer can't be run
  unattended on a machine where `sudo` needs a password. See `bootstrap/README.md`.

## Variables

* `homebrew_user`: the user that owns the installation and runs `brew`. Defaults to the connecting user.
* `homebrew_taps`: third-party taps to trust and add.
* `homebrew_formulae`: formulae to install.
* `homebrew_casks`: casks to install (macOS only).
