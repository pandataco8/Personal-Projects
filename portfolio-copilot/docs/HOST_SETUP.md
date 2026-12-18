# Hosting Portfolio Copilot on your server: guide for the server admin

Thanks for hosting this. This page is for the person who **administers the
server**. It covers the few admin steps that need `sudo`. Everything else
(installing the app, its secrets, scheduling) is done by the app's owner from
their own unprivileged account.

If you use Claude Code (or another assistant) on the server, you can hand it
this file as instructions. Each step says what to run and how to check it.

## What will run on your server

- A small Python app under **one normal user account** (no `sudo`, no root, no Docker).
- Four **systemd user timers** owned by that account: a weekday evening job,
  a twice-daily check, a weekly report and a monthly report. Each run takes a few seconds and very little CPU and RAM.
- **Disk:** about 300 MB (Python, dependencies and a small SQLite database).
- **Network:** **outbound HTTPS only**, to a brokerage API, Discord and an AI API.
  **No inbound ports** and no listening services.
- The app reads account data only. It never places trades.

## What you need from the owner

- Their **SSH public key**: one line starting with `ssh-ed25519` (or `ssh-rsa`).
  They can print it on their machine with `cat ~/.ssh/id_ed25519.pub`.
  A public key is safe to send over chat or email.
- The **username** they'd like (below it's `<username>`; something like `copilot` works).

## Steps (about 10 minutes)

Run these as an admin with `sudo`. Replace `<username>` everywhere.

### 1. Check the OS and systemd version

```bash
lsb_release -ds          # Ubuntu 20.04 or newer is fine
systemctl --version | head -1   # needs systemd 235+ (Ubuntu 20.04+ has it)
```

The timers carry their own time zone (US Eastern), so you **don't** need to
change the server's time zone.

### 2. Create the account (no password, no sudo)

```bash
sudo adduser --disabled-password --gecos "" <username>
sudo chmod 700 /home/<username>
```

Don't add this user to the `sudo` group. The app doesn't need it.

### 3. Install the owner's SSH key

```bash
sudo install -d -m 700 -o <username> -g <username> /home/<username>/.ssh
echo 'PASTE-THE-OWNER-PUBLIC-KEY-LINE-HERE' | sudo tee /home/<username>/.ssh/authorized_keys >/dev/null
sudo chown <username>:<username> /home/<username>/.ssh/authorized_keys
sudo chmod 600 /home/<username>/.ssh/authorized_keys
```

If your SSH config restricts logins, allow the new user:

```bash
sudo grep -riE '^\s*(AllowUsers|AllowGroups)' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/ 2>/dev/null
# If that prints anything, add <username> to the list, then:
sudo sshd -t && sudo systemctl reload ssh
```

### 4. Let the account's timers run while it's logged out

```bash
sudo loginctl enable-linger <username>
loginctl show-user <username> --property=Linger   # should print Linger=yes
```

Without this, the scheduled jobs only run while the owner is logged in.

### 5. Make sure a few basic tools exist

```bash
sudo apt update
sudo apt install -y curl git rsync sqlite3 ca-certificates
```

The owner installs the Python toolchain (`uv`) inside their own home
directory. No system-wide Python changes are needed.

### 6. Give the owner a way to reach SSH

Pick whichever matches your setup. Please **don't open new ports to the
internet** just for this.

- **SSH already reachable** (for example a cloud VM, or a port you already
  forward): nothing to do. Just send the address and port.
- **Home server behind a router (recommended): [Tailscale](https://tailscale.com).**
  If the server runs Tailscale, use *Share* on the machine in the Tailscale
  admin console to share it with the owner's Tailscale account. They connect to
  its Tailscale name or `100.x.y.z` address. Nothing is exposed to the internet.
- **Same home network only:** the owner can connect only while on your LAN.
  This works for setup, but they'll need one of the options above for the
  weekly re-login (see below).

### 7. Send these back to the owner

- the server address (hostname, IP, or Tailscale name)
- the SSH port, if not 22
- the username you created

The owner checks it with `ssh <username>@<address>` and takes it from there.

## Ongoing: what to expect

- **Weekly SSH logins:** the brokerage makes the owner re-approve the
  connection every 7 days, so they'll SSH in about once a week for a minute.
- **Reboots and updates:** fine at any time. The timers catch up on missed
  runs automatically after a reboot. Keeping security updates on
  (`unattended-upgrades`) is appreciated.
- **No admin action is needed** after setup.

## Privacy and security (please read)

This account will hold the owner's **private credentials and financial data**,
in files only that account can read. Because admins can read any file on a
server, the owner is trusting you with them. Please:

- **don't open, copy or back up** files in `/home/<username>` (exclude it from
  any backups or images you share or store elsewhere);
- **tell the owner right away** if the server may have been compromised, or
  before you reinstall, sell or decommission it, so they can revoke their keys;
- leave the account's files and timers alone. If something misbehaves, ask
  the owner, or stop it with the steps below.

## Stopping or removing it

```bash
# Pause everything (keeps the account and its files):
sudo loginctl disable-linger <username>
sudo pkill -u <username>       # ends any running session or job

# Remove completely (deletes the account and all its files):
sudo loginctl disable-linger <username>
sudo deluser --remove-home <username>
```

Please let the owner know before removing it, so they can revoke their
credentials first.
