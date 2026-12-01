# iDotMatrix Hub

This turns your 32×32 iDotMatrix pixel frame into a live dashboard that shows:

- **Clock + weather**: big clock, weather icon and temperature, with no API key needed.
- **Email**: unread count, plus a scrolling alert with sender and subject when new mail arrives. Works with Gmail, Outlook, Yahoo and any other IMAP inbox.
- **Slack**: real-time alerts for **DMs** and **@mentions**, and optionally for @here or keywords.
- **Phone app notifications**: WhatsApp, Instagram, Telegram and others, pushed from your phone.
- **Live statuses / counters**: anything you want, for example unread counts per app, CPU or a build status.

```
 ┌────────────┐   ┌────────────┐   ┌────────────┐
 │ 18:47      │   │▌MAIL     3 │   │ # DM       │
 │ ☁  27°     │   │▌SLACK    2 │   │   PRIYA    │
 │▌3 ▌2 ▌1    │   │▌WHATS   14 │   │ CAN YOU RE…│ ← scrolls
 └────────────┘   └────────────┘   └────────────┘
   home screen     unread summary     new alert
```

## Is it safe for my warranty?

**Yes.** The hub sends the same Bluetooth commands the official iDotMatrix app sends. It uses the open-source [`idotmatrix`](https://github.com/derkalle4/python3-idotmatrix-library) library to do that. Nothing is flashed, the case is never opened, and the original firmware is never touched. To go back to normal, stop the hub and open the iDotMatrix app again.

> The frame accepts **one Bluetooth connection at a time**. Close the iDotMatrix phone app (or turn off phone Bluetooth) while the hub is running.

## 1. What you need

- A computer that stays **on and within Bluetooth range** of the frame. This can be a Windows PC, a Mac, a Linux box or a **Raspberry Pi**. A Pi Zero 2 W or Pi 3/4/5 is a great always-on option.
- **Python 3.11 or newer**.

## 2. Install

```bash
cd idotmatrix-hub
python -m venv .venv
# Windows:  .venv\Scripts\activate
# mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp config.example.toml config.toml      # Windows: copy config.example.toml config.toml
```

Find your frame and test it:

```bash
python -m hub --scan          # prints the address of frames named IDM-xxxx
python -m hub --test-alert    # shows a demo alert on the frame
```

Put the address in `config.toml` under `[device]`. If you leave it empty, the hub connects to the first frame it finds.

Want to see the screens without the frame? Run `python -m hub --preview`. It writes PNG/GIF files to `./preview/`.

## 3. Configure the sources

Edit `config.toml`. Every source has `enabled = true/false`.

### Weather

Set `city = "Your City"`, or set `latitude` / `longitude`. Weather data comes from [Open-Meteo](https://open-meteo.com/), which is free and needs no key.

### Email (Gmail example)

1. Turn on **2-Step Verification** on your Google account.
2. Create an **App Password** at <https://myaccount.google.com/apppasswords>.
3. In `config.toml`, set `[mail] enabled = true` and fill in `username` and `password` (the 16-character app password, **not** your normal password).

The unread count goes down automatically when you read mail anywhere. The hub opens the inbox **read-only**, so it never marks anything as read. Add more `[[mail.accounts]]` blocks for more inboxes.

| Provider | host |
|---|---|
| Gmail | `imap.gmail.com` |
| Outlook / Hotmail | `outlook.office365.com` |
| Yahoo | `imap.mail.yahoo.com` (needs an app password) |
| Zoho | `imap.zoho.com` / `imap.zoho.in` |
| iCloud | `imap.mail.me.com` (needs an app-specific password) |

### Slack (DMs + mentions)

You create a small private Slack app that reads messages **as you**. It never posts anything.

1. Go to <https://api.slack.com/apps>, then **Create New App → From a manifest**, and pick your workspace.
2. Paste this manifest:

   ```yaml
   display_information:
     name: LED Frame Hub
   oauth_config:
     scopes:
       user:
         - im:history
         - mpim:history
         - channels:history
         - groups:history
         - users:read
   settings:
     event_subscriptions:
       user_events:
         - message.im
         - message.mpim
         - message.channels
         - message.groups
     socket_mode_enabled: true
     token_rotation_enabled: false
   ```

3. Under **Basic Information → App-Level Tokens**, click **Generate Token**, add the scope `connections:write`, and copy the `xapp-…` token into `app_token`.
4. Under **Install App**, click **Install to Workspace**, then copy the **User OAuth Token** (`xoxp-…`) into `user_token`.
5. Set `[slack] enabled = true`.

Notes:
- Some company workspaces require **admin approval** to install apps. If the install button asks for approval, you'll need to ask your Slack admin.
- Slack doesn't let apps see your real "unread" state. A DM or mention therefore counts as unread until you **reply in that conversation** or `clear_after_minutes` passes.
- Use `keywords = ["urgent"]` to also alert on specific words in any channel you're in. Use `muted_channel_ids` to ignore noisy channels.

### Phone notifications (WhatsApp, Instagram, …)

The hub runs a small web endpoint on your Wi-Fi network: `http://<computer-ip>:8765`. First set a long random `key` in `[webhook]`. Then have your phone send notifications to that endpoint.

**Android: free [MacroDroid](https://www.macrodroid.com/) app (or Tasker)**

1. **Trigger:** *Notification → Notification Received*. Select the apps you want (WhatsApp, Instagram, …).
2. **Action:** *Web Interactions → HTTP Request*
   - Method: `POST`
   - URL: `http://192.168.1.50:8765/notify` (your computer's local IP)
   - Header: `X-Hub-Key` = your key
   - Body (JSON): `{"app":"…","title":"…","text":"…"}`. Fill the three values with MacroDroid's *magic text*: notification **app name**, **title** and **text**.
3. Save, then send yourself a WhatsApp message to test.

**iPhone:** iOS doesn't let any app read other apps' notifications, so full forwarding isn't possible. What you *can* do:
- Use **Shortcuts → Automation → Message** (iMessage/SMS) with *Get Contents of URL* (POST to `/notify`).
- Use email and Slack, which the hub watches directly and don't need the phone.
- Use apps with their own integrations, for example via IFTTT/Zapier webhooks. This needs the hub reachable from the internet (e.g. a Tailscale or Cloudflare tunnel), so think about that carefully.

**Other webhook calls.** You can use these from scripts, Home Assistant, IFTTT and so on:

```bash
KEY=your-key; HUB=http://192.168.1.50:8765

# Alert + unread +1
curl -X POST $HUB/notify -H "X-Hub-Key: $KEY" -H 'Content-Type: application/json' \
     -d '{"app":"WhatsApp","title":"Mom","text":"Call me"}'

# Set an unread count directly (0 clears it) - no alert
curl -X POST "$HUB/count?key=$KEY&app=Instagram&count=4"

# A live status row (empty value removes it; ttl in seconds is optional)
curl -X POST "$HUB/status?key=$KEY&id=cpu&label=CPU&value=42%25&color=ffcc00&ttl=120"

# Clear one app (or everything, without app=)
curl -X POST "$HUB/clear?key=$KEY&app=WhatsApp"

# See current state
curl "$HUB/?key=$KEY"
```

Known apps get their own colors and short labels, for example `WHATS` green, `INSTA` pink and `TGRAM` blue. You can override them with `color=ff0000` and `label=ABCDE`.

## 4. How the screen behaves

- **Home:** the clock updates every minute and the weather every 15 min. The bottom row shows the date, or colored unread badges when something is waiting.
- **Summary:** when anything is unread, the frame switches to a list screen (up to 4 rows) every ~30 s, for `rotate_seconds`.
- **Alerts:** a new message flashes the header, then scrolls the message in big letters. If many arrive at once (more than 3), they're combined into one "N NEW" alert.
- **Quiet hours:** the frame dims and skips alert animations (counts still update).

## 5. Run it automatically

**Raspberry Pi / Linux (systemd)**: create `/etc/systemd/system/led-hub.service`:

```ini
[Unit]
Description=iDotMatrix Hub
After=bluetooth.target network-online.target

[Service]
WorkingDirectory=/home/pi/idotmatrix-hub
ExecStart=/home/pi/idotmatrix-hub/.venv/bin/python -m hub
Restart=always
RestartSec=10
User=pi

[Install]
WantedBy=multi-user.target
```

Then run `sudo systemctl enable --now led-hub` and check the logs with `journalctl -u led-hub -f`.

**Windows:** in Task Scheduler, create a task that runs at log on. Program: `C:\path\to\idotmatrix-hub\.venv\Scripts\pythonw.exe`, arguments `-m hub`, "Start in" the `idotmatrix-hub` folder.

**macOS:** use a LaunchAgent, or simply keep `python -m hub` running in a terminal. Allow Bluetooth for your terminal the first time macOS asks.

## Troubleshooting

| Problem | Fix |
|---|---|
| `No iDotMatrix device found` | Close the phone app, power-cycle the frame, move it closer, and run `--scan` again. |
| Alerts take a few seconds to appear | That's the GIF upload over Bluetooth. Set `scroll_step = 3` or lower `alert_max_chars` for smaller uploads. |
| Gmail `AUTHENTICATIONFAILED` | Use an App Password, not your Google password. |
| Slack `not_allowed_token_type` / `invalid_auth` | `user_token` must start with `xoxp-` and `app_token` with `xapp-`. |
| Phone can't reach the webhook | Phone and computer must be on the same Wi-Fi. Allow port 8765 in the computer's firewall. |
| Text looks odd | The frame uses a tiny 3×5 pixel font. Emoji and non-Latin characters are skipped. |

## Security

- `config.toml` holds passwords and tokens. It's in `.gitignore`, so **never commit it**.
- The webhook only listens on your local network and needs the shared key. Don't port-forward it to the internet.

## Project layout

```
hub/
  main.py         display loop, quiet hours, CLI
  display.py      Bluetooth (idotmatrix) + preview output
  render.py       screens and pixel-art icons
  font.py         3x5 pixel font
  state.py        shared counters / statuses / alert queue
  sources/
    weather.py    Open-Meteo
    mail.py       IMAP unread + new-mail alerts
    slack.py      Socket Mode DMs / mentions
    webhook.py    HTTP endpoint for phone notifications + statuses
```
