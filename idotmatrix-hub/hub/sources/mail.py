"""Unread email via IMAP (Gmail, Outlook, Yahoo, Zoho, iCloud, ...).

Counts UNSEEN messages in the inbox. The count drops automatically when you
read mail anywhere (phone, web, desktop). New arrivals trigger an alert.
The mailbox is opened read-only, so nothing is ever marked as read.
"""

from __future__ import annotations

import asyncio
import email
import imaplib
import logging
from email.header import decode_header, make_header
from email.utils import parseaddr

from ..config import hex_to_rgb
from ..state import Alert, HubState

log = logging.getLogger("hub.mail")


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:  # noqa: BLE001
        return value


def _check(acct: dict, known: set[bytes] | None) -> tuple[set[bytes], list[tuple[str, str]]]:
    """Blocking IMAP check. Returns (unseen_uids, [(sender, subject) for new ones])."""
    host = acct["host"]
    port = int(acct.get("port", 993))
    with imaplib.IMAP4_SSL(host, port, timeout=30) as m:
        m.login(acct["username"], acct["password"])
        m.select(acct.get("folder", "INBOX"), readonly=True)
        typ, data = m.uid("search", None, "UNSEEN")
        if typ != "OK":
            raise RuntimeError(f"IMAP search failed: {typ}")
        uids = set(data[0].split()) if data and data[0] else set()
        fresh: list[tuple[str, str]] = []
        if known is not None:
            new_uids = sorted(uids - known, key=int)[-5:]  # at most 5 alerts per check
            for uid in new_uids:
                typ, msg = m.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
                if typ != "OK" or not msg or not isinstance(msg[0], tuple):
                    continue
                parsed = email.message_from_bytes(msg[0][1])
                name, addr = parseaddr(_decode(parsed.get("From")))
                sender = name or addr.split("@")[0]
                fresh.append((sender, _decode(parsed.get("Subject")) or "(no subject)"))
        return uids, fresh


async def run_account(state: HubState, acct: dict, key: str) -> None:
    label = acct.get("label", "MAIL")
    color = hex_to_rgb(acct.get("color") or "#1e96f5")
    interval = max(20, int(acct.get("poll_seconds", 60)))
    if not acct.get("host") or not acct.get("username") or not acct.get("password"):
        log.warning("%s: incomplete account (host/username/password) - skipped", label)
        return
    known: set[bytes] | None = None  # None on first run: don't alert for old unread mail
    while True:
        try:
            uids, fresh = await asyncio.to_thread(_check, acct, known)
            known = uids
            state.set_count(key, label, len(uids), color, icon="mail")
            state.status(key, True, f"{acct['username']}: connected, {len(uids)} unread")
            for sender, subject in fresh:
                log.info("%s: new mail from %s: %s", label, sender, subject)
                state.push_alert(Alert("mail", "mail", None, sender, subject, badge=len(uids)))
            await asyncio.sleep(interval)
        except imaplib.IMAP4.error as exc:
            log.error("%s: IMAP login/command error: %s (check username/app password)", label, exc)
            state.status(key, False, f"{acct.get('username')}: login failed ({exc}). For Gmail use an App Password, "
                                     "not your normal password.")
            await asyncio.sleep(600)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: mail check failed: %s (retrying in 2 min)", label, exc)
            state.status(key, False, f"{acct.get('username')}: can't reach the mail server ({exc}). Retrying.")
            await asyncio.sleep(120)


async def run(state: HubState, cfg: dict) -> None:
    accounts = cfg.get("accounts", [])
    if not accounts:
        log.warning("mail: enabled but no accounts added yet (Connections tab)")
        return
    poll = cfg.get("poll_seconds", 60)
    await asyncio.gather(*(
        run_account(state, {"poll_seconds": poll, **acct}, f"mail:{i}") for i, acct in enumerate(accounts)
    ))
