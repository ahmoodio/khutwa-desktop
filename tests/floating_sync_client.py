"""Observe actual GTK3 timer widgets during the isolated moving-clock test."""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from floating_window import FloatingWindow, main


class SyncClient(FloatingWindow):
    def __init__(self, *args, **kwargs):
        self.report = Path(os.environ["KHUTWA_TEST_SYNC_REPORT"])
        self.observed = []
        self.last_observed = None
        super().__init__(*args, **kwargs)

    def record(self, stale=False):
        key = (self.heartbeat, stale)
        if not self.packet or key == self.last_observed:
            return
        self.last_observed = key
        self.observed.append({"heartbeat": self.heartbeat, "timer": self.timer.get_text(),
                              "token": self.packet["token"], "kind": self.packet["kind"],
                              "stale": stale, "complete_enabled": self.complete.get_sensitive()})
        temporary = self.report.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.observed))
        temporary.replace(self.report)

    def apply_packet(self, value):
        previous = self.heartbeat
        super().apply_packet(value)
        if self.heartbeat != previous:
            self.record()

    def read_state(self):
        result = super().read_state()
        if time.monotonic() - self.last_update > 4:
            self.record(stale=True)
        return result


if __name__ == "__main__":
    raise SystemExit(main(window_factory=SyncClient))
