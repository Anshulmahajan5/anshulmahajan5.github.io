"""Notifications shown on this PC (Windows only) - no Slack app or tokens needed.

Reads the same pop-ups you see in the corner of the screen (Slack, Teams,
WhatsApp, Outlook, Discord...) through Windows' notification-access feature.
Web apps in a browser (Slack / WhatsApp / Gmail / Teams in Brave, Chrome or
Edge) are recognised from the site name inside the notification.

Windows asks for permission once:
  Settings -> Privacy & security -> Notifications -> let apps access your notifications.
macOS does not allow apps to read other apps' notifications.

Limits: only what the app actually pops up (Slack doesn't pop up for the
conversation you're looking at, and its "message preview" setting decides
whether the text is included). Counts clear after `clear_after_minutes`.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import sys
import time

from ..state import Alert, HubState
from .phone import app_meta

log = logging.getLogger("hub.pcnotify")

# website -> app name, for notifications coming from a browser
WEB_APPS = {
    "slack.com": "Slack",
    "web.whatsapp.com": "WhatsApp",
    "whatsapp.com": "WhatsApp",
    "mail.google.com": "Gmail",
    "teams.microsoft.com": "Teams",
    "teams.live.com": "Teams",
    "outlook.live.com": "Outlook",
    "outlook.office.com": "Outlook",
    "discord.com": "Discord",
    "web.telegram.org": "Telegram",
    "instagram.com": "Instagram",
    "messenger.com": "Messenger",
    "linkedin.com": "LinkedIn",
}
BROWSERS = ("brave", "chrome", "edge", "firefox", "opera", "vivaldi", "arc")
MAIL_APPS = ("outlook", "mail", "gmail", "thunderbird")


def classify(app: str, texts: list[str]) -> str:
    """Real app name for a notification (browser notifications -> the website's app)."""
    low = app.lower()
    if any(b in low for b in BROWSERS) or not app:
        blob = " ".join(texts).lower()
        for site, name in WEB_APPS.items():
            if site in blob:
                return name
    if "teams" in low:
        return "Teams"
    return app or "App"


def wanted(app: str, cfg: dict) -> bool:
    if cfg.get("all_apps"):
        return not any(i.lower() in app.lower() for i in cfg.get("ignore", []) if i)
    return any(w.lower() in app.lower() for w in cfg.get("apps", []) if w)


def _read(notif) -> tuple[str, list[str]]:
    from winrt.windows.ui.notifications import KnownNotificationBindings

    try:
        app = notif.app_info.display_info.display_name or ""
    except Exception:  # noqa: BLE001
        app = ""
    texts: list[str] = []
    try:
        binding = notif.notification.visual.get_binding(KnownNotificationBindings.toast_generic)
        if binding is not None:
            texts = [t.text for t in binding.get_text_elements() if t.text]
    except Exception:  # noqa: BLE001
        pass
    return app, texts


async def run(state: HubState, cfg: dict) -> None:
    if sys.platform != "win32":
        state.status("pc_notify", False, "Only works on Windows. macOS doesn't let apps read other apps' "
                                         "notifications. Use the Slack connection instead.")
        return
    try:
        from winrt.windows.ui.notifications import NotificationKinds
        from winrt.windows.ui.notifications.management import (
            UserNotificationListener,
            UserNotificationListenerAccessStatus as Access,
        )
    except ImportError:
        state.status("pc_notify", False, "Missing Windows parts: run start-windows.bat again (it installs them).")
        return

    listener = UserNotificationListener.current
    access = listener.get_access_status()
    if access != Access.ALLOWED:
        try:
            access = await listener.request_access_async()
        except Exception as exc:  # noqa: BLE001
            log.warning("pc notifications: access request failed: %s", exc)
    if access != Access.ALLOWED:
        state.status("pc_notify", False,
                     "Windows hasn't allowed notification access. Open Settings -> Privacy & security -> "
                     "Notifications and turn on access for apps (and Python), then turn this off and on again.")
        return

    ttl = float(cfg.get("clear_after_minutes", 30)) * 60
    seen: set[int] | None = None  # first read: don't alert for old notifications
    state.pcn_log = collections.deque(maxlen=25)  # what Windows reported (shown in Connections)
    stats = {"seen": 0, "shown": 0, "since": time.time(), "in_center": 0}

    def report():
        last = state.pcn_log[0] if state.pcn_log else None
        msg = f"Reading this PC's notifications. {stats['in_center']} in the notification centre now, " \
              f"{stats['seen']} new since start, {stats['shown']} shown on the frame."
        if last:
            msg += f" Last: {last['app']} at {time.strftime('%H:%M', time.localtime(last['time']))}."
        elif time.time() - stats["since"] > 600:
            msg += (" Nothing new from Windows yet - if Slack messages arrive but nothing appears here, "
                    "see 'Slack not showing?' below.")
        state.status("pc_notify", True, msg)

    report()
    log.info("pc notifications: access allowed, watching")
    errors = 0
    while True:
        try:
            notifs = await listener.get_notifications_async(NotificationKinds.TOAST)
            stats["in_center"] = len(notifs)
            ids = set()
            fresh = []
            for n in notifs:
                nid = int(n.id)
                ids.add(nid)
                if seen is not None and nid not in seen:
                    fresh.append(n)
            seen = ids
            for n in fresh:
                raw_app, texts = _read(n)
                app = classify(raw_app, texts)
                stats["seen"] += 1
                ok = wanted(app, cfg)
                state.pcn_log.appendleft({"time": time.time(), "app": app, "raw": raw_app,
                                          "title": (texts[0] if texts else "")[:40],
                                          "shown": ok, "why": "" if ok else "not in your app list"})
                if not ok:
                    log.info("pc notification ignored (not in app list): %s", app)
                    continue
                stats["shown"] += 1
                title = texts[0] if texts else app
                body = " ".join(t for t in texts[1:] if not any(s in t.lower() for s in WEB_APPS))
                low = app.lower()
                if "slack" in low:
                    state.bump("pcn:slack", "SLACK", (170, 70, 235), "slack", ttl=ttl)
                    state.push_alert(Alert("slack", "slack", None, title, body))
                elif any(m in low for m in MAIL_APPS):
                    state.bump(f"pcn:{low}", "MAIL", (30, 150, 245), "mail", ttl=ttl)
                    count = state.counters[f"pcn:{low}"].count
                    state.push_alert(Alert("mail", "mail", None, title, body, badge=count))
                else:
                    label, color, icon = app_meta(app)
                    state.bump(f"pcn:{low}", label, color, icon, ttl=ttl)
                    state.push_alert(Alert("phone", icon, color, title, body))
                state.notifications.appendleft({"app": app, "label": app_meta(app)[0], "color": app_meta(app)[1],
                                                "title": title, "text": body, "time": time.time()})
                log.info("pc notification: %s | %s | %s", app, title, body[:60])
            report()
            errors = 0
        except Exception as exc:  # noqa: BLE001
            errors += 1
            if errors in (1, 10):
                log.warning("pc notifications: read failed: %s", exc)
            state.status("pc_notify", False, f"Couldn't read notifications ({exc}). Retrying.")
        await asyncio.sleep(2)
