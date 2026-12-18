# Deploying to an always-on Ubuntu server

The copilot runs as four systemd **user** timers. No inbound ports are opened;
the only network traffic is outbound HTTPS to Schwab, Discord and the Claude API.

| Timer | When (US Eastern) | What it does |
|---|---|---|
| `portfolio-snapshot` | Mon–Fri 16:20 | Saves the daily snapshot, then checks it against your policy. Holidays are skipped. A close summary (account values and the day's change, with any triggered rules marked urgent) goes to `#daily`; new alerts also go to `#alerts`; `#system` hears only about failures or an expired login. |
| `portfolio-weekly-memo` | Sun 18:00 | Posts the weekly memo to `#weekly-memo` (needs `ANTHROPIC_API_KEY` in `.env`; falls back to facts only without it). |
| `portfolio-monthly-report` | 1st of the month, 09:00 | Posts Roth room, last month's deposits and a short review to `#monthly-plan`. |
| `portfolio-login-check` | Daily 09:00 and 19:00 | From day 6 of the 7-day Schwab login, posts a reminder to `#system` until you log in again. |

## 1. Server basics (once)

**Using someone else's server?** Send the admin
[HOST_SETUP.md](HOST_SETUP.md) instead of doing this section. They create
an unprivileged account for you with your SSH key and enable *linger*. Then
skip to "Install uv" below and continue from step 2.

Ubuntu 22.04+ recommended. As a normal (non-root) user with SSH-key login:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git curl sqlite3 unattended-upgrades ufw rsync
sudo timedatectl set-timezone America/New_York
sudo ufw allow OpenSSH && sudo ufw enable
```

Install uv (as your own user, no sudo needed):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # then open a new shell
```

Disable SSH password logins (`PasswordAuthentication no` in
`/etc/ssh/sshd_config`, then `sudo systemctl restart ssh`) once your key works.

## 2. Copy the project

From your development machine (replace `user@server`):

```bash
rsync -av --exclude-from=deploy/rsync-exclude.txt ./ user@server:~/portfolio-copilot/
```

Add `-e 'ssh -p PORT'` if SSH is not on port 22, or use a `Host` entry in
`~/.ssh/config`. Nothing in `private/` is copied: the server does its own
Schwab login and starts its own snapshot history, and personal notes stay on
your machine. (`git clone` of the public repo works too.)

## 3. Copy your policy and create `.env` on the server

The analyzer needs your Investment Policy Statement. `private/` is not
copied by rsync, so copy it explicitly:

Quote remote commands that contain `~`, or your own machine expands it first.

```bash
ssh user@server 'mkdir -p -m 700 ~/portfolio-copilot/private'
scp private/ips.yaml user@server:~/portfolio-copilot/private/ips.yaml
```

Then create `.env`:

Either type it on the server:

```bash
cd ~/portfolio-copilot
cp .env.example .env && chmod 600 .env && nano .env
```

or copy your existing file over SSH (encrypted in transit):

```bash
scp .env user@server:~/portfolio-copilot/.env
ssh user@server 'chmod 600 ~/portfolio-copilot/.env'
```

Never paste secrets into a chat, issue, or commit.

## 4. Install the timers

```bash
cd ~/portfolio-copilot
./deploy/install.sh
```

The script installs runtime dependencies, tightens permissions (`.env` 600,
`private/` 700), installs the units with your project path, enables the
timers, and enables *linger* so they run while you are logged out.

## 5. Log in to Schwab on the server

```bash
.venv/bin/python src/cli.py login
```

The login URL prints in your SSH session. Open it in your own browser, log in,
then paste the `https://127.0.0.1:8182/?code=...` URL back into the SSH
session within about 30 seconds. Use the URL from **this** run only; an old
tab gives a "mismatching state" error. Repeat weekly when `#system` reminds you.

## 6. Check it

```bash
.venv/bin/python src/cli.py discord-test               # "online" in #system
systemctl --user start portfolio-snapshot.service      # run a snapshot now
journalctl --user -u portfolio-snapshot -n 20 --no-pager
systemctl --user list-timers --no-pager                # next scheduled runs
```

## Updating and removing

```bash
# after copying new code
uv sync --frozen --no-dev && ./deploy/install.sh

./deploy/install.sh --uninstall   # removes timers; keeps .env, token and data
```
