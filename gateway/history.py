# history.py - last N readings per bed (bonus) + the sorted report (bonus).

from config import HISTORY_SIZE
from rules import sort_beds


class History:
    """Keeps the last HISTORY_SIZE readings of every bed."""

    def __init__(self, bed_ids, size=HISTORY_SIZE):
        self.size = size
        self.data = {b: [] for b in bed_ids}

    def add(self, bed_id, hr, temp, state):
        rows = self.data[bed_id]
        rows.append((hr, temp, state))
        if len(rows) > self.size:
            del rows[0]

    def hr_values(self, bed_id):
        return [r[0] for r in self.data[bed_id]]

    def temp_values(self, bed_id):
        return [r[1] for r in self.data[bed_id]]

    def last(self, bed_id):
        rows = self.data[bed_id]
        return rows[-1] if rows else None


def build_report(beds, history=None):
    """List of beds sorted from MOST to LEAST urgent.

    A bed whose data stopped is still listed (as UNKNOWN) - it is never hidden.
    """
    report = []
    for b in sort_beds(beds):
        bed = beds[b]
        row = {
            "bed": b,
            "state": bed["state"],
            "reason": bed["reason"],
            "hr": bed.get("hr"),
            "temp": bed.get("temp"),
            "age_s": bed.get("age_s"),
        }
        if history is not None:
            row["hr_hist"] = history.hr_values(b)
        report.append(row)
    return report
