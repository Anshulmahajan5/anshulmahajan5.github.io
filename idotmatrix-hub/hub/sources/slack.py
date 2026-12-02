"""Slack DMs and @mentions, delivered in real time over Socket Mode.

Needs a small Slack app you create yourself (see README). It acts with *your*
user token, so it sees exactly the DMs and channels you can see. Nothing is
ever posted or marked as read.

Unread tracking: Slack's API doesn't expose your real unread state, so an item
counts as "pending" until either you send a message in that conversation (you
replied => you've seen it) or `clear_after_minutes` passes.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from ..state import Alert, HubState

log = logging.getLogger("hub.slack")

IGNORED_SUBTYPES = {
    "message_changed", "message_deleted", "channel_join", "channel_leave",
    "bot_message", "channel_topic", "channel_purpose", "channel_name",
    "group_join", "group_leave", "message_replied", "reminder_add",
}


class SlackWatcher:
    def __init__(self, state: HubState, cfg: dict) -> None:
        self.state = state
        self.cfg = cfg
        self.color = (170, 70, 235)
        self.clear_after = float(cfg.get("clear_after_minutes", 30)) * 60
        self.notify_dms = cfg.get("notify_dms", True)
        self.notify_mentions = cfg.get("notify_mentions", True)
        self.notify_here = cfg.get("notify_here_channel", False)
        self.keywords = [k.lower() for k in cfg.get("keywords", [])]
        self.muted_channels = set(cfg.get("muted_channel_ids", []))
        self.pending: dict[str, list[float]] = {}  # channel id -> arrival times
        self.names: dict[str, str] = {}
        self.me: str | None = None

    # ---- helpers -------------------------------------------------------
    async def name_of(self, user_id: str | None) -> str:
        if not user_id:
            return "SLACK"
        if user_id not in self.names:
            try:
                info = await self.web.users_info(user=user_id)
                p = info["user"].get("profile", {})
                self.names[user_id] = (
                    p.get("display_name") or p.get("real_name") or info["user"].get("name") or user_id
                )
            except Exception as exc:  # noqa: BLE001
                log.debug("users.info failed for %s: %s", user_id, exc)
                self.names[user_id] = "SLACK"
        return self.names[user_id]

    async def clean_text(self, text: str) -> str:
        async def user_sub(m: re.Match) -> str:
            return "@" + (await self.name_of(m.group(1))).split()[0]

        # <@U123> -> @Name
        out, last = [], 0
        for m in re.finditer(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>", text):
            out += [text[last:m.start()], await user_sub(m)]
            last = m.end()
        text = "".join(out) + text[last:]
        text = re.sub(r"<!(here|channel|everyone)[^>]*>", r"@\1", text)
        text = re.sub(r"<#C[A-Z0-9]+\|([^>]*)>", r"#\1", text)
        text = re.sub(r"<(?:https?|mailto):[^|>]+\|([^>]+)>", r"\1", text)
        text = re.sub(r"<(https?://[^>]+)>", "LINK", text)
        text = re.sub(r":[a-z0-9_+\-]+:", "", text)  # :emoji:
        return text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")

    def refresh_count(self) -> None:
        cutoff = time.time() - self.clear_after
        for ch in list(self.pending):
            self.pending[ch] = [t for t in self.pending[ch] if t > cutoff]
            if not self.pending[ch]:
                del self.pending[ch]
        total = sum(len(v) for v in self.pending.values())
        self.state.set_count("slack", "SLACK", total, self.color, icon="slack")

    # ---- event handling ------------------------------------------------
    async def on_event(self, event: dict) -> None:
        if event.get("type") != "message" or event.get("hidden"):
            return
        if event.get("subtype") in IGNORED_SUBTYPES or event.get("bot_id"):
            return
        channel = event.get("channel", "")
        user = event.get("user")
        text = event.get("text") or ""
        ctype = event.get("channel_type", "")

        if user == self.me:
            # You wrote in this conversation -> treat it as read.
            if self.pending.pop(channel, None) is not None:
                self.refresh_count()
            return
        if channel in self.muted_channels:
            return

        is_dm = ctype in ("im", "mpim")
        mentioned = f"<@{self.me}>" in text
        here = self.notify_here and re.search(r"<!(here|channel|everyone)", text)
        keyword = any(k in text.lower() for k in self.keywords)

        if is_dm and self.notify_dms:
            header = "DM"
        elif mentioned and self.notify_mentions:
            header = "MENTION"
        elif here or keyword:
            header = "KEYWORD"
        else:
            return

        self.pending.setdefault(channel, []).append(time.time())
        self.refresh_count()
        sender = await self.name_of(user)
        body = await self.clean_text(text) or "(attachment)"
        log.info("slack %s from %s: %s", header, sender, body[:80])
        self.state.push_alert(Alert("slack", "slack", None, sender, body))

    # ---- main ----------------------------------------------------------
    async def run(self) -> None:
        from slack_sdk.socket_mode.aiohttp import SocketModeClient
        from slack_sdk.socket_mode.response import SocketModeResponse
        from slack_sdk.web.async_client import AsyncWebClient

        self.web = AsyncWebClient(token=self.cfg["user_token"].strip())
        auth = await self.web.auth_test()
        self.me = auth["user_id"]
        log.info("slack: signed in as %s in workspace %s", auth.get("user"), auth.get("team"))
        self.who = f"@{auth.get('user')} in {auth.get('team')}"

        client = SocketModeClient(app_token=self.cfg["app_token"].strip(), web_client=self.web)

        async def listener(c, req) -> None:
            # Always ack first so Slack doesn't retry.
            await c.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
            if req.type == "events_api":
                try:
                    await self.on_event(req.payload.get("event", {}))
                except Exception:  # noqa: BLE001
                    log.exception("slack: error handling event")

        client.socket_mode_request_listeners.append(listener)
        await client.connect()
        log.info("slack: listening for DMs and mentions (Socket Mode)")
        self.state.status("slack", True, f"Connected as {self.who}. Listening for DMs and mentions.")
        while True:  # client reconnects by itself; we just expire old items
            await asyncio.sleep(30)
            self.refresh_count()


def token_problem(cfg: dict) -> str | None:
    """Plain-English explanation of what's wrong with the pasted tokens, if anything."""
    user, app = (cfg.get("user_token") or "").strip(), (cfg.get("app_token") or "").strip()
    if not user and not app:
        return "Not set up yet: follow the 4 steps below to create your Slack app and paste its two tokens."
    if user.startswith("xoxb-"):
        return ("The User token box has a Bot token (xoxb-). Use the 'User OAuth Token' (starts with xoxp-) "
                "from OAuth & Permissions.")
    if not user.startswith("xoxp-"):
        return "User token missing or wrong: it must start with xoxp- (OAuth & Permissions -> User OAuth Token)."
    if app.startswith(("xoxb-", "xoxp-")):
        return "The App token box has an OAuth token. Use the App-Level Token (starts with xapp-)."
    if not app.startswith("xapp-"):
        return ("App token missing or wrong: it must start with xapp- (Basic Information -> App-Level Tokens, "
                "scope connections:write).")
    return None


HINTS = {
    "invalid_auth": "Slack rejected the token - copy it again, or reinstall the app (Install App -> Reinstall).",
    "token_revoked": "That token was revoked - reinstall the app and paste the new User OAuth Token.",
    "not_allowed_token_type": "Wrong token type in one of the boxes - User token = xoxp-, App token = xapp-.",
    "missing_scope": "The app is missing a permission - recreate it from the manifest below, then reinstall.",
    "invalid_app_token": "The App token (xapp-) is wrong - generate one with scope connections:write.",
}


async def run(state: HubState, cfg: dict) -> None:
    problem = token_problem(cfg)
    if problem:
        log.error("slack: %s", problem)
        state.status("slack", False, problem)
        return
    while True:
        try:
            await SlackWatcher(state, cfg).run()
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
            hint = next((h for code, h in HINTS.items() if code in text), "")
            if "socket" in text.lower() and "mode" in text.lower():
                hint = "Turn on Socket Mode for the app (Settings -> Socket Mode), or recreate it from the manifest."
            log.warning("slack: connection problem: %s (retrying in 60 s)", exc)
            state.status("slack", False, (hint or f"Connection problem: {text}") + " Retrying in 60 s.")
            await asyncio.sleep(60)
