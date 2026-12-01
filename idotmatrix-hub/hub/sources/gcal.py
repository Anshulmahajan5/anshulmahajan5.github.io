"""Google Calendar: meeting countdown + a wake-up alarm before your first meeting.

Schedule (as requested):
  * At `check_time` (default 7 pm) look at tomorrow's first meeting and set the
    alarm `lead_minutes` before it (15 min ... 2 h, chosen in the control panel).
  * Re-check every hour overnight.
  * Within `close_window_minutes` (2 h) of the alarm, re-check every
    `close_interval_minutes` (5-10 min) to catch last-minute changes.
  * If the first meeting is cancelled or moved, the alarm follows the new first
    meeting. If no meetings remain that day, the alarm is turned off.

The iDotMatrix frame has no alarm function that can be set over Bluetooth, so
the alarm is run by this program: at alarm time the frame flashes a WAKE UP
card and the computer plays a sound. The computer must stay on and awake.
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
from datetime import date, datetime, time as dtime, timedelta

from ..config import DATA_DIR
from ..state import HubState
from ..system import play_alarm_sound

log = logging.getLogger("hub.calendar")

SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
CLIENT_FILE = DATA_DIR / "google_client.json"
TOKEN_FILE = DATA_DIR / "google_token.json"
ALARM_FILE = DATA_DIR / "alarm_state.json"
SKIP_TYPES = {"workingLocation", "outOfOffice", "focusTime", "birthday"}


def local_tz():
    return datetime.now().astimezone().tzinfo


def parse_hhmm(s: str) -> dtime:
    h, m = str(s).strip().split(":")
    return dtime(int(h), int(m))


def fmt_time(dt: datetime | None) -> str:
    return dt.strftime("%a %d %b, %I:%M %p").replace(" 0", " ") if dt else "-"


# --------------------------------------------------------------------------
# Pure logic (unit-testable)
# --------------------------------------------------------------------------
def filter_events(raw: list[dict], cfg: dict) -> list[dict]:
    """Google event resources -> sorted meetings [{id, title, start, end, link}]."""
    ignore = [w.lower() for w in cfg.get("ignore_words", []) if w]
    out = []
    for ev in raw:
        if ev.get("status") == "cancelled" or ev.get("eventType") in SKIP_TYPES:
            continue
        start, end = ev.get("start", {}), ev.get("end", {})
        if "dateTime" not in start:  # all-day event
            continue
        attendees = ev.get("attendees", [])
        if any(a.get("self") and a.get("responseStatus") == "declined" for a in attendees):
            continue
        if cfg.get("only_with_attendees") and not any(
                not a.get("self") and not a.get("resource") for a in attendees):
            continue
        title = ev.get("summary") or "(no title)"
        if any(w in title.lower() for w in ignore):
            continue
        tz = local_tz()
        out.append({
            "id": ev.get("id", ""),
            "title": title,
            "start": datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00")).astimezone(tz),
            "end": datetime.fromisoformat(end.get("dateTime", start["dateTime"]).replace("Z", "+00:00")).astimezone(tz),
            "link": ev.get("hangoutLink") or ev.get("htmlLink", ""),
        })
    out.sort(key=lambda m: m["start"])
    return out


def next_check_time(now: datetime, alarm_at: datetime | None, cfg: dict, meeting_soon: bool) -> datetime:
    """When to look at the calendar next.

    meeting_soon: a meeting starts within 3 h, so keep the countdown fresh (10 min).
    """
    close = timedelta(minutes=int(cfg.get("close_window_minutes", 120)))
    close_every = timedelta(minutes=max(5, min(10, int(cfg.get("close_interval_minutes", 5)))))
    hourly = timedelta(hours=1)
    cands = []
    if alarm_at and alarm_at > now:
        if alarm_at - now <= close:
            cands.append(now + close_every)
        else:
            cands.append(min(now + hourly, alarm_at - close))
    else:
        cands.append(now + hourly)
    ct = parse_hhmm(cfg.get("check_time", "19:00"))
    evening = datetime.combine(now.date(), ct, tzinfo=now.tzinfo)
    if evening <= now:
        evening += timedelta(days=1)
    cands.append(evening)
    if meeting_soon:
        cands.append(now + timedelta(minutes=10))
    return min(cands)


def target_day(now: datetime, cfg: dict) -> date:
    """After the evening check time we plan for tomorrow, before it for today."""
    return now.date() + timedelta(days=1) if now.time() >= parse_hhmm(cfg.get("check_time", "19:00")) else now.date()


# --------------------------------------------------------------------------
# Service
# --------------------------------------------------------------------------
class CalendarService:
    def __init__(self, state: HubState, get_cfg) -> None:
        self.state = state
        self.get_cfg = get_cfg
        self.creds = None
        self.wake = asyncio.Event()
        self.next_check: datetime | None = None
        self.target: date | None = None
        self.first: dict | None = None
        self.alarm_at: datetime | None = None
        self.history: collections.deque[str] = collections.deque(maxlen=40)
        self.handled: dict[str, str] = {}
        self.fetcher = self._fetch_google  # swappable for tests
        self.account = ""
        self._load_handled()

    # ---- persistence ---------------------------------------------------
    def _load_handled(self) -> None:
        try:
            self.handled = json.loads(ALARM_FILE.read_text())
        except Exception:  # noqa: BLE001
            self.handled = {}

    def _save_handled(self) -> None:
        cutoff = (date.today() - timedelta(days=3)).isoformat()
        self.handled = {k: v for k, v in self.handled.items() if k >= cutoff}
        DATA_DIR.mkdir(exist_ok=True)
        ALARM_FILE.write_text(json.dumps(self.handled))

    # ---- auth ------------------------------------------------------------
    @staticmethod
    def save_client_file(text: str) -> None:
        data = json.loads(text)
        if "installed" not in data:
            if "web" in data:
                raise ValueError("That is a 'Web application' client. Create an OAuth client of type "
                                 "'Desktop app' instead (step 4).")
            raise ValueError("This doesn't look like a Google OAuth client JSON file.")
        DATA_DIR.mkdir(exist_ok=True)
        CLIENT_FILE.write_text(json.dumps(data))

    def _load_creds(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        if not TOKEN_FILE.exists():
            return None
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        if not creds.valid and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json())
        return creds

    def _oauth_flow(self):
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SCOPES)
        creds = flow.run_local_server(
            port=0, open_browser=True, timeout_seconds=300,
            success_message="Pixel Hub is connected to Google Calendar. You can close this tab.")
        TOKEN_FILE.write_text(creds.to_json())
        return creds

    async def connect(self) -> None:
        if not CLIENT_FILE.exists():
            raise ValueError("Upload your OAuth client JSON first (step 5).")
        self._status(connecting=True, message="Waiting for you to sign in to Google in your browser...")
        try:
            self.creds = await asyncio.to_thread(self._oauth_flow)
            log.info("calendar: connected")
            self.history.appendleft(f"{datetime.now():%H:%M} Connected to Google Calendar")
        finally:
            self._status(connecting=False)
        self.check_now()

    def disconnect(self) -> None:
        TOKEN_FILE.unlink(missing_ok=True)
        self.creds = None
        self.alarm_at = self.first = None
        self.state.meetings = []
        self._status(message="Disconnected")

    # ---- fetching --------------------------------------------------------
    def _fetch_google(self, day: date, cfg: dict) -> list[dict]:
        from googleapiclient.discovery import build

        service = build("calendar", "v3", credentials=self.creds, cache_discovery=False)
        if not self.account:
            try:
                self.account = service.calendarList().get(calendarId="primary").execute().get("id", "")
            except Exception:  # noqa: BLE001
                pass
        tz = local_tz()
        start = datetime.combine(day, dtime.min, tzinfo=tz)
        end = start + timedelta(days=1)
        raw = []
        for cal_id in cfg.get("calendar_ids") or ["primary"]:
            res = service.events().list(
                calendarId=cal_id, timeMin=start.isoformat(), timeMax=end.isoformat(),
                singleEvents=True, orderBy="startTime", maxResults=100,
            ).execute()
            raw += res.get("items", [])
        # keep only meetings that *start* on that day
        return [m for m in filter_events(raw, cfg) if m["start"].date() == day]

    # ---- main loop ---------------------------------------------------------
    def check_now(self) -> None:
        self.next_check = None
        self.wake.set()

    async def run(self) -> None:
        asyncio.create_task(self._sound_loop())
        try:
            self.creds = await asyncio.to_thread(self._load_creds)
        except Exception as exc:  # noqa: BLE001
            log.warning("calendar: saved sign-in no longer works (%s) - reconnect in the Calendar tab", exc)
            self.creds = None
        while True:
            full = self.get_cfg()
            cfg = full["calendar"]
            now = datetime.now().astimezone()
            if not cfg.get("enabled"):
                self._status(message="Calendar is turned off")
                self.state.meetings = []
            elif self.creds is None and self.fetcher == self._fetch_google:
                self._status(message="Not connected to Google yet")
            else:
                tgt = target_day(now, cfg)
                if self.next_check is None or now >= self.next_check or tgt != self.target:
                    await self._check(now, tgt, cfg, full)
                self._tick_alarm(now, cfg)
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

    async def _check(self, now: datetime, tgt: date, cfg: dict, full: dict) -> None:
        try:
            today = await asyncio.to_thread(self.fetcher, now.date(), cfg)
            target_meetings = today if tgt == now.date() else await asyncio.to_thread(self.fetcher, tgt, cfg)
            self.state.meetings = [m for m in today + (target_meetings if tgt != now.date() else [])
                                   if m["end"] > now]
            self._plan(now, tgt, target_meetings, cfg)
            soon = full["display"].get("meeting_window_minutes", 15) > 0 and any(
                timedelta(0) < m["start"] - now < timedelta(hours=3) for m in self.state.meetings)
            self.next_check = next_check_time(now, self.alarm_at, cfg, soon)
            self._status(last_check=now.isoformat(), error="")
        except Exception as exc:  # noqa: BLE001
            log.warning("calendar: check failed: %s", exc)
            self.history.appendleft(f"{now:%H:%M} Check failed: {exc}")
            self.next_check = now + timedelta(minutes=5)
            self._status(error=str(exc))
        self._status()

    def _plan(self, now: datetime, tgt: date, meetings: list[dict], cfg: dict) -> None:
        lead = timedelta(minutes=int(cfg.get("lead_minutes", 30)))
        first = meetings[0] if meetings else None
        prev = self.first if self.target == tgt else None
        self.target = tgt
        self.first = first
        new_alarm = first["start"] - lead if (first and cfg.get("alarm_enabled", True)) else None
        if self.handled.get(tgt.isoformat()) == "fired":
            new_alarm = None  # already woke you up for this day
        elif first and first["start"] <= now:
            new_alarm = None  # first meeting already started

        # Describe what changed
        stamp = f"{now:%H:%M}"
        if first is None:
            msg = f"No meetings on {tgt:%a %d %b} - alarm off"
        else:
            msg = f"First meeting {tgt:%a}: {first['title']} at {first['start']:%I:%M %p}"
        if prev and first and (prev["id"], prev["start"]) != (first["id"], first["start"]):
            msg = f"First meeting changed -> {first['title']} at {first['start']:%I:%M %p}"
            log.info("calendar: %s", msg)
        elif prev and not first:
            log.info("calendar: first meeting removed - alarm turned off")
        if new_alarm != self.alarm_at:
            log.info("calendar: alarm %s", f"set for {fmt_time(new_alarm)}" if new_alarm else "off")
        self.alarm_at = new_alarm
        self.history.appendleft(f"{stamp} {msg}" + (f" -> alarm {new_alarm:%I:%M %p}" if new_alarm else ""))

    # ---- alarm ---------------------------------------------------------------
    def _tick_alarm(self, now: datetime, cfg: dict) -> None:
        a = self.state.alarm
        if a.get("ringing"):
            meeting_started = a.get("meeting") and a["meeting"].get("start") and a["meeting"]["start"] <= now
            if now >= a["until"] or meeting_started:
                log.info("calendar: alarm stopped automatically")
                self.state.alarm = {"ringing": False}
            return
        if a.get("snooze_until") and now >= a["snooze_until"]:
            self._ring(now, cfg, a.get("meeting"))
            return
        if self.alarm_at and now >= self.alarm_at and self.target:
            key = self.target.isoformat()
            if self.handled.get(key) != "fired":
                self.handled[key] = "fired"
                self._save_handled()
                self._ring(now, cfg, self.first)
                self.alarm_at = None

    def _ring(self, now: datetime, cfg: dict, meeting: dict | None, test: bool = False) -> None:
        minutes = 0.5 if test else int(cfg.get("ring_minutes", 10))
        self.state.alarm = {"ringing": True, "meeting": meeting, "until": now + timedelta(minutes=minutes),
                            "test": test}
        log.info("calendar: ALARM ringing%s", f" for {meeting['title']}" if meeting else "")
        self.history.appendleft(f"{now:%H:%M} Alarm rang" + (" (test)" if test else ""))
        self.state.poke()

    def dismiss(self) -> None:
        self.state.alarm = {"ringing": False}
        self.state.poke()

    def snooze(self) -> None:
        cfg = self.get_cfg()["calendar"]
        now = datetime.now().astimezone()
        meeting = self.state.alarm.get("meeting")
        self.state.alarm = {"ringing": False, "meeting": meeting,
                            "snooze_until": now + timedelta(minutes=int(cfg.get("snooze_minutes", 5)))}
        self.state.poke()

    def test_alarm(self) -> None:
        now = datetime.now().astimezone()
        self._ring(now, self.get_cfg()["calendar"],
                   {"title": "Test alarm", "start": now + timedelta(minutes=30)}, test=True)

    async def _sound_loop(self) -> None:
        while True:
            await asyncio.sleep(2)
            if self.state.alarm.get("ringing") and self.get_cfg()["calendar"].get("sound", True):
                await asyncio.to_thread(play_alarm_sound)

    # ---- UI status -------------------------------------------------------------
    def _status(self, **extra) -> None:
        c = self.state.calendar
        c.update(extra)
        a = self.state.alarm
        c.update({
            "has_client": CLIENT_FILE.exists(),
            "connected": self.creds is not None or self.fetcher != self._fetch_google,
            "account": self.account,
            "target": self.target.isoformat() if self.target else None,
            "first": {"title": self.first["title"], "start": self.first["start"].isoformat()} if self.first else None,
            "alarm_at": self.alarm_at.isoformat() if self.alarm_at else None,
            "next_check": self.next_check.isoformat() if self.next_check else None,
            "ringing": bool(a.get("ringing")),
            "snooze_until": a["snooze_until"].isoformat() if a.get("snooze_until") else None,
            "history": list(self.history),
        })
        if "message" not in extra and not c.get("connecting"):
            if self.first is None and self.target:
                c["message"] = f"No meetings on {self.target:%A} - alarm off"
            elif self.alarm_at:
                c["message"] = f"Alarm set for {fmt_time(self.alarm_at)}"
            elif self.first:
                c["message"] = "Alarm already handled for this day" if self.handled.get(
                    self.target.isoformat()) else "Alarm is turned off"
        self.state.poke()
