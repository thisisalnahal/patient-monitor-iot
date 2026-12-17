# rules.py - the DECISION logic of the gateway (pure functions, no hardware).
#
# classify_bed()          -> NORMAL / WARNING / CRITICAL / UNKNOWN + the reason
# build_station_command() -> what the nurse station (Node C) must show / sound

from config import (
    DEFAULT_LIMITS,
    HR_VALID_MIN, HR_VALID_MAX, TEMP_VALID_MIN, TEMP_VALID_MAX,
    HR_HYSTERESIS, TEMP_HYSTERESIS,
)

# Higher number = more urgent. Used to sort beds and to decide the buzzer.
SEVERITY = {"NORMAL": 0, "WARNING": 1, "UNKNOWN": 2, "CRITICAL": 3}

LED_FOR = {
    "NORMAL": "green",
    "WARNING": "yellow",
    "CRITICAL": "red",
    "UNKNOWN": "yellow_blink",
}

BUZZER_FOR = {
    "NORMAL": "off",
    "WARNING": "beep",          # intermittent
    "CRITICAL": "on",           # continuous
    "UNKNOWN": "slow_beep",     # slow, different from the others
}


def _high(name, value, limit, margin):
    """Reason text if `value` is above `limit` (or still inside the hysteresis band)."""
    if value > limit:
        return "%s %s > %s" % (name, value, limit)
    if margin and value > round(limit - margin, 2):
        return "%s %s still above %s (hysteresis hold)" % (name, value, round(limit - margin, 2))
    return None


def _low(name, value, limit, margin):
    if value < limit:
        return "%s %s < %s" % (name, value, limit)
    if margin and value < round(limit + margin, 2):
        return "%s %s still below %s (hysteresis hold)" % (name, value, round(limit + margin, 2))
    return None


def classify_bed(hr, temp, call_active, limits=None, prev_state="NORMAL"):
    """Return (state, reason) for one bed.

    Order of the rules (first match wins):
      1. call button            -> CRITICAL  (the course says it ALWAYS raises CRITICAL)
      2. missing / impossible   -> UNKNOWN   (never guess a normal value)
      3. beyond critical limits -> CRITICAL
      4. beyond normal limits   -> WARNING
      5. otherwise              -> NORMAL

    Hysteresis: if the bed was already in alert (prev_state), the value must
    return HR_HYSTERESIS / TEMP_HYSTERESIS inside the limit before it is released.
    """
    lim = limits or DEFAULT_LIMITS

    # 1) nurse call always wins
    if call_active:
        return "CRITICAL", "call button pressed"

    # 2) bad data -> UNKNOWN
    if hr is None:
        return "UNKNOWN", "missing heart rate"
    if temp is None:
        return "UNKNOWN", "missing temperature"
    if not (HR_VALID_MIN <= hr <= HR_VALID_MAX):
        return "UNKNOWN", "hr %s is impossible (valid %d-%d)" % (hr, HR_VALID_MIN, HR_VALID_MAX)
    if not (TEMP_VALID_MIN <= temp <= TEMP_VALID_MAX):
        return "UNKNOWN", "temp %s is impossible (valid %s-%s)" % (temp, TEMP_VALID_MIN, TEMP_VALID_MAX)

    was_critical = prev_state == "CRITICAL"
    was_alert = prev_state in ("WARNING", "CRITICAL")
    hr_c = HR_HYSTERESIS if was_critical else 0
    t_c = TEMP_HYSTERESIS if was_critical else 0
    hr_w = HR_HYSTERESIS if was_alert else 0
    t_w = TEMP_HYSTERESIS if was_alert else 0

    # 3) critical
    why = (_high("hr", hr, lim["HR_CRIT_HIGH"], hr_c) or _low("hr", hr, lim["HR_CRIT_LOW"], hr_c)
           or _high("temp", temp, lim["TEMP_CRIT_HIGH"], t_c) or _low("temp", temp, lim["TEMP_CRIT_LOW"], t_c))
    if why:
        return "CRITICAL", why

    # 4) warning
    why = (_high("hr", hr, lim["HR_MAX"], hr_w) or _low("hr", hr, lim["HR_MIN"], hr_w)
           or _high("temp", temp, lim["TEMP_MAX"], t_w) or _low("temp", temp, lim["TEMP_MIN"], t_w))
    if why:
        return "WARNING", why

    # 5) all good
    return "NORMAL", "values in range"


def sort_beds(beds):
    """Bed ids ordered from most to least urgent (ties: lower bed number first)."""
    return sorted(beds, key=lambda b: (-SEVERITY[beds[b]["state"]], b))


def build_station_command(beds, muted=None):
    """Build the message for the nurse station (Node C).

    beds  : {bed_id: {"state": ...}}
    muted : {bed_id: severity_when_muted}  (nurse pressed "ack")

    A muted bed only silences the BUZZER. The LED / screen still show the real
    state, and the bed is un-muted automatically if it gets worse.
    """
    muted = muted or {}
    order = sort_beds(beds)

    # Check if all beds are NORMAL
    all_normal = all(
        beds[b]["state"] == "NORMAL"
        for b in beds
    )

    if all_normal:
        worst = "ALL"
        status = "NORMAL"
    else:
        worst = order[0]
        status = beds[worst]["state"]

    buzzer = "off"
    loudest = 0
    for b in order:
        state = beds[b]["state"]
        sev = SEVERITY[state]
        if sev == 0:
            continue
        if b in muted and sev <= muted[b]:
            continue                      # silenced by the nurse
        if sev > loudest:
            loudest = sev
            buzzer = BUZZER_FOR[state]

    summary = " ".join("%d:%s" % (b, beds[b]["state"][0]) for b in sorted(beds))
    return {
        "status": status,
        "worst_bed": worst,
        "led": LED_FOR[status],
        "buzzer": buzzer,
        "summary": summary,          # e.g. "1:N 2:W 3:C"
    }
