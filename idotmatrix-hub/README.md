# Pixel Hub for iDotMatrix 32×32

Pixel Hub turns your iDotMatrix pixel frame into a live desk dashboard. You control it from an easy control panel in your browser.

| On the frame | When |
|---|---|
| ⏰ **Wake-up alarm** | Before your first Google Calendar meeting (15 min to 2 h, you choose) |
| ✉️ **New mail** / 💬 **Slack** / 📱 **phone notification** | The moment one arrives |
| 📅 **Meeting countdown** | When a meeting is about to start |
| 🎵 **Now playing** | Music is playing (Spotify, YouTube, Apple Music…), with time and progress |
| 🎬 **Render progress** | Render-queue jobs (B-Renderon, Blender Render Queue…): job, %, ETA or frame, number of jobs, "renders done" alert |
| 🕑 **Clock · Weather + PC · PC usage · App status · Notifications · Unread** | Otherwise, rotating |

You choose the order in **Screens → What wins the screen**. Every screen has an on/off switch, a color and a **Customize** panel. Examples:
- **Mail:** three layouts: sender + subject, big unread count, or sender only.
- **Slack and phone:** hide the message text for privacy.
- **Music:** choose which parts to show.
- **Meeting countdown:** minutes or mm:ss.
- **Render:** the bottom line shows ETA, elapsed time or frame number.
- **Weather + PC:** pick which rows to show.
- **Clock:** can use the frame's built-in clock.

## When nothing is going on

When you **step away from the PC** (no mouse/keyboard for a few minutes) the frame can play an **animation**, and while you're using the PC you get the clock / weather / PC screens. A "when nothing is happening" mode is also available. The animation is, either on its own or alternating with the clock, weather and PC screens. Set this up in *Screens → When nothing is going on*.
- **The frame's built-in animations:** tick the ones you like (sparkles, rainbow sweeps…) and Pixel Hub **cycles through them** every few minutes, in your colors. The frame draws them itself, so **no images are ever sent**.
- **Your own GIF:** any GIF or PNG, resized to 32×32 automatically. It's sent once, and then the frame loops it by itself.

The animated gallery inside the iDotMatrix phone app lives in that app's own online library, which other programs can't read. The frame's built-in effects and your own GIFs work.

## Sharing the frame with the iDotMatrix app

The frame's Bluetooth accepts **one connection at a time**. That's built into the frame, so the phone app and Pixel Hub can't both be connected at once. Instead:
- **Let the iDotMatrix app connect** (dashboard or tray menu, for 15 min, 30 min, 1 h or until you resume): Pixel Hub hands the frame back and disconnects. Use the phone app, then click **Resume** or wait.
- **When Pixel Hub closes or steps aside**, the frame shows *its own content* by default: Pixel Hub leaves its drawing mode, so the frame goes back to what the iDotMatrix app last gave it, such as a GIF from the app's library. You can choose a built-in clock, built-in animation or screen off instead (Settings → Frame sharing). Use **Try it now (20 s)** to see what your frame does.
- **Idle option "The frame's own GIF"** (Screens → When nothing is going on): when nothing is happening, Pixel Hub steps back and the frame plays the GIF you set in the iDotMatrix app. It takes over again for alerts.
- If the PC shuts down or sleeps suddenly, the frame keeps showing the last screen it had.

## Frame care (longer LED life)

- **Update limit.** Clock, weather, PC, music and render screens update at most every **15 s (Gentle)**, 6 s (Balanced) or 2 s (Live). Alarms and new messages are always instant, and an unchanged image is never re-sent. In testing, one minute of music took 4 updates in Gentle mode instead of 30. The frame may save every image to its memory, so fewer updates is safer.
- **The screen sleeps when you're away.** After N minutes without mouse or keyboard it dims or turns off, and it wakes briefly for new messages. During quiet hours it can dim or turn off too.
- **Brightness limit and dimmed borders.** The border is lit on every screen, so it's dimmed to spread the wear.
- **Black backgrounds.** Most LEDs are off most of the time.
- **Built-in clock option.** Uses the frame's own clock, so no images are sent while it shows.
- The **Frame care** card shows live counts of frame updates (last hour and last 24 h).

## Light on your PC

- Runs at **low priority**, so renders and games always come first.
- **Eco mode** (default) takes one shared process scan every 10 s. GPU stats come from NVIDIA's driver library, so no programs are launched.
- The control panel stops polling when its browser tab is hidden.
- In testing Pixel Hub used **about 0.05–0.2% CPU and about 67 MB RAM**. Settings → Performance shows your live numbers.

> **Warranty-safe.** Pixel Hub uses the same Bluetooth commands as the official iDotMatrix app. Nothing is installed on the frame, and its firmware is never touched. To go back to normal, quit Pixel Hub and open the iDotMatrix app.

## The app (Windows)

Download **PixelHub-Windows** (a folder with `PixelHub.exe`), keep the folder together, and double-click `PixelHub.exe`.
- You get its own window, plus a **tray icon** next to the clock. Right-click the tray icon for Frame on/off, Test alert, **Start with Windows** and Quit.
- **Closing the window keeps Pixel Hub running** in the tray, so the frame keeps working.
- Starting it a second time just brings the window back.
- Settings are saved in the `data` folder next to `PixelHub.exe`. To keep your current settings, copy your old `data` folder there.

GitHub builds the app automatically and tests it on Windows (`.github/workflows/pixelhub-windows.yml`, recipe in `packaging/`).
Windows may say "Windows protected your PC" the first time, because the app isn't signed with a paid certificate. Click *More info → Run anyway*.

## Start it from the source code

1. Install **Python 3.10+** from <https://www.python.org/downloads/>. On Windows, tick **"Add python.exe to PATH"**.
2. Double-click the start file:
   - **Windows:** `start-windows.bat`
   - **Mac:** `start-mac-linux.command`. The first time, right-click it → *Open*.
   - **Linux:** `./start-mac-linux.command`

The first start takes about a minute while it installs. Then the Pixel Hub window opens, with a tray icon next to the clock. To see every message while troubleshooting, use `start-with-console.bat`.

To try it without the frame, run `python -m hub --preview`.

## The control panel

- **Dashboard:** a live copy of what's on your frame, plus a big status board (time, weather, Slack, mail, next meeting, music, render, PC usage, app status).
- **Screens:** priority order, on/off switches, colors, timings and quiet hours. *Show on frame* previews any screen.
- **Calendar & Alarm:** a step-by-step guide to connect Google Calendar, your alarm settings, and the alarm status.
- **Connections:** frame, weather, email, phone, Slack, PC apps, music and render.
- **Settings:** keep the computer awake, ports, and where your data is stored.
- **Logs:** what Pixel Hub is doing.

Every change saves and applies immediately.

## Things to keep in mind

- **Keep this computer on and awake, with Pixel Hub running.** Pixel Hub stops the computer from sleeping by default, but the computer must not be shut down or have its lid closed.
- The frame connects over **Bluetooth**, so keep it within about 10 m of the computer. **Close the iDotMatrix phone app**, because the frame accepts only one connection at a time.
- Phone notifications need your **phone on the same Wi-Fi network** as the computer.
- **The alarm is run by Pixel Hub.** The frame has no alarm that can be set over Bluetooth, so at alarm time Pixel Hub makes the frame flash **WAKE UP** and plays a sound on the computer. Snooze or dismiss it in the control panel.

## How the alarm decides

1. At **7 pm** (you can change this), it reads tomorrow's calendar and sets the alarm *X minutes* before the first meeting.
2. It re-checks **every hour overnight**.
3. In the last **2 hours** before the alarm, it checks **every 5–10 minutes** to catch last-minute changes.
4. If the first meeting is **moved or cancelled**, the alarm follows the new first meeting. If **no meetings remain** that day, the alarm turns off.

It skips all-day events, meetings you declined, "Focus time" / out-of-office blocks and any words you list. Optionally, it can also skip events with no other people in them.

## Setup guides

All of these are also in the control panel, next to the settings they belong to.

- **Google Calendar:** *Calendar & Alarm* tab, 7 steps (about 10 min). Pixel Hub asks only for read-only access, and the sign-in is stored in `data/` on your computer.
- **Gmail:** create an [App password](https://myaccount.google.com/apppasswords). This needs 2-Step Verification.
- **Slack, Teams, WhatsApp, Outlook… on Windows (easiest):** *Connections → PC notifications* shows this PC's notification pop-ups on the frame, including web apps in Brave/Chrome/Edge, with no tokens. Windows asks once for notification access. You only get what the app pops up, and Slack's "Show message preview" setting decides whether the text is included. macOS doesn't allow this.
- **Slack direct connection (Mac, or Slack app closed):** *Connections → Slack → Create my Slack app* opens Slack with everything pre-filled, then paste the two tokens.
- **Android notifications:** use MacroDroid's *Notification Received → HTTP Request*. *Connections → Phone* shows the exact URL and key to use.
- **iPhone:** iOS doesn't let apps read other apps' notifications. Mail and Slack still work directly.
- **Render queue (B-Renderon, Blender Render Queue, command line):** background Blender jobs are detected automatically, showing job name, frame range and number of jobs. For an **exact %** (frames + samples, so stills too), install `extras/blender_pixelhub.py` as an add-on and click **Save Preferences** in every Blender version your queue uses. Jobs launched with `--factory-startup` skip add-ons. They still show, just without a %.
- **Other apps/scripts:** `POST http://127.0.0.1:8766/api/render {"name":"KeyShot","progress":0.4,"eta":600}`.
- **Music:** works on Windows (anything in the volume pop-up), Mac (Spotify / Apple Music) and Linux (install `playerctl`).
- **GPU usage:** NVIDIA cards only.

## If something isn't working

Every source shows a status line in **Connections**, either a green ✅ or a ⚠️ with the reason and the fix. For example:
- "The User token box has a Bot token (xoxb-)…"
- "Can't reach open-meteo.com; check internet, VPN or firewall"
- "Login failed. For Gmail use an App Password…"

The **Logs** tab has the details.

## Your data

Settings, passwords and the Google sign-in are saved in the `data/` folder, on this computer only. The control panel only accepts connections from this computer. The phone endpoint (port 8765) is open on your Wi-Fi but needs the secret key. **Never share or commit the `data/` folder.**

## Files

```
start-windows.bat / start-mac-linux.command   double-click to run
hub/app.py          startup, settings, sources
hub/screens.py      decides what the frame shows (priority order)
hub/render.py       the 32x32 pixel cards
hub/display.py      Bluetooth connection to the frame
hub/web.py          control panel server   hub/static/  control panel UI
hub/sources/        gcal (calendar+alarm), mail, slack, phone, weather,
                    pcstats, media (music), render_watch
extras/blender_pixelhub.py   Blender add-on for exact render progress
```
