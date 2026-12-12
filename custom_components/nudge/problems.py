"""Problems: every error or warning Nudge hits goes to three places.

1. Home Assistant's log, as a WARNING: at most once an hour per kind of problem, with
   how many times it happened since, so a repeating problem doesn't flood the log
   (a real phone delivered one tap 8 times, giving 22 identical warnings).
2. Nudge's own log (Download diagnostics, and the sensor's `problems` attribute).
3. The phone, for problems that change what the person sees ("couldn't create the
   Costco zone", "can't read Google Tasks"), once until the problem is resolved,
   so nothing fails silently.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from .engine import NudgeEngine

_LOGGER = logging.getLogger(__name__)
QUIET = timedelta(hours=1)  # same kind of problem: log again at most this often


class Problems:
    def __init__(self, engine: NudgeEngine) -> None:
        self.engine = engine
        self._last_logged: dict[str, datetime] = {}
        self._repeats: dict[str, int] = {}
        self._notified: set[str] = set()
        self._since: dict[str, datetime] = {}  # kind -> when it started (for notify_after)

    def report(
        self,
        kind: str,
        message: str,
        *,
        notify: bool = False,
        notify_after: timedelta | None = None,
        exc: BaseException | None = None,
    ) -> None:
        """Record a problem. notify_after: only tell the phone if it lasts this long."""
        now = dt_util.utcnow()
        self._since.setdefault(kind, now)
        last = self._last_logged.get(kind)
        if last is None or now - last >= QUIET:
            repeats = self._repeats.pop(kind, 0)
            extra = f" (happened {repeats} more times in the last hour)" if repeats else ""
            _LOGGER.warning("%s%s", message, extra, exc_info=exc)
            self.engine.claude.record(
                event="problem", kind=kind, message=message, error=(str(exc) or type(exc).__name__) if exc else None
            )
            self._last_logged[kind] = now
            self._changed()
        else:
            self._repeats[kind] = self._repeats.get(kind, 0) + 1
        due = notify or (notify_after is not None and now - self._since[kind] >= notify_after)
        if due and kind not in self._notified:
            self._notified.add(kind)
            self.engine.hass.async_create_task(self._tell_phone(kind, message))

    def resolved(self, kind: str, message: str | None = None) -> None:
        """The problem is gone: log that once, and let a new occurrence notify again."""
        if kind not in self._since:
            return
        self._since.pop(kind, None)
        self._last_logged.pop(kind, None)
        self._repeats.pop(kind, None)
        was_notified = kind in self._notified
        self._notified.discard(kind)
        text = message or f"Resolved: {kind}"
        _LOGGER.info("%s", text)
        self.engine.claude.record(event="problem_resolved", kind=kind, message=text)
        self._changed()
        if was_notified:
            self.engine.hass.async_create_task(
                self.engine._notify({"message": "clear_notification", "data": {"tag": f"nudge-problem-{kind}"}})
            )

    def _changed(self) -> None:
        """Refresh the sensor (its `problems` attribute)."""
        for listener in self.engine._listeners:
            listener()

    async def _tell_phone(self, kind: str, message: str) -> None:
        from .const import PRIORITY

        data: dict[str, Any] = {"tag": f"nudge-problem-{kind}", "channel": PRIORITY["low"]["channel"]}
        await self.engine._notify({"title": "⚠️ Nudge", "message": message, "data": data}, report=False)
