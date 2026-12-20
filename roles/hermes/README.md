# hermes

Installs [Hermes](https://github.com/NousResearch/hermes-agent), the agent framework that Karl's
assistant "Oscar" runs on, and the services around it. macOS only.

## What it does

1. Clones the private configuration repository (settings, memories, skills, service definitions) to
   `~/.hermes`, using the GitHub CLI login already on the host.
2. Runs the official Hermes installer, once. After that Hermes updates itself, with `hermes update`.
3. Installs the local voice stack: speech tools, the speech-to-speech server, and a speech-to-text model.
4. When `hermes_enabled` is true: loads the supporting services (dashboard, its proxy, the voice and
   speech servers, and the agent's Chrome) and publishes the dashboard to the tailnet.

## What it deliberately leaves alone

* **Secrets and state.** The agent's API keys, databases and session history are not in the configuration
  repository, and are copied from the previous host by hand.
* **The gateway service.** Hermes generates and manages that one itself (`hermes gateway install`), and
  its commands only work reliably from a shell inside the Mac's desktop session, not over SSH.
* **Logins and permissions.** Signing in to the services the agent uses, and granting it macOS privacy
  permissions (Calendar, Reminders, Photos, and so on), needs someone at the screen.

## Requirements

* Homebrew, with `gh`, `uv`, `node`, `caddy` and `ffmpeg` installed: the `homebrew` and `user_karl` roles
  take care of those.
* `gh auth login` already done on the host, as the configuration repository is private.
* For `hermes_enabled`: the user logged in at the Mac's screen, and Tailscale running.

## Variables

* `hermes_enabled`: whether to load the agent's services on this host (default: `false`).
* `hermes_user`: the user that the agent runs as (default: the connecting user).
* `hermes_voice_enabled`: whether to install the voice stack (default: `true`).
* `hermes_config_repo`: the configuration repository (default: `karlmdavis/justdavis-hermes`).

See `defaults/main.yml` for the rest.
