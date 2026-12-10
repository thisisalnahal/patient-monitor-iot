from config import (
    HR_MIN,
    HR_MAX,
    HR_CRIT_LOW,
    HR_CRIT_HIGH,
    TEMP_MIN,
    TEMP_MAX,
    TEMP_CRIT_LOW,
    TEMP_CRIT_HIGH,
    HR_VALID_MIN,
    HR_VALID_MAX,
    TEMP_VALID_MIN,
    TEMP_VALID_MAX,
    HR_HYSTERESIS,
    TEMP_HYSTERESIS,
)

SEVERITY = {
    "CRITICAL": 3,
    "UNKNOWN": 2,
    "WARNING": 1,
    "NORMAL": 0,
}


def classify_bed(hr, temp, call_pressed, limits=None, prev_state="NORMAL"):
    cfg = limits or {
        "HR_MIN": HR_MIN,
        "HR_MAX": HR_MAX,
        "HR_CRIT_LOW": HR_CRIT_LOW,
        "HR_CRIT_HIGH": HR_CRIT_HIGH,
        "TEMP_MIN": TEMP_MIN,
        "TEMP_MAX": TEMP_MAX,
        "TEMP_CRIT_LOW": TEMP_CRIT_LOW,
        "TEMP_CRIT_HIGH": TEMP_CRIT_HIGH,
    }

    if hr is None or temp is None:
        return "UNKNOWN", "missing sensor value"

    if not (HR_VALID_MIN <= hr <= HR_VALID_MAX):
        return "UNKNOWN", f"hr {hr} out of range"

    if not (TEMP_VALID_MIN <= temp <= TEMP_VALID_MAX):
        return "UNKNOWN", f"temp {temp} out of range"

    if call_pressed:
        return "CRITICAL", "call button pressed"

    if hr < cfg["HR_CRIT_LOW"]:
        return "CRITICAL", f"hr {hr} < {cfg['HR_CRIT_LOW']}"
    if hr > cfg["HR_CRIT_HIGH"]:
        return "CRITICAL", f"hr {hr} > {cfg['HR_CRIT_HIGH']}"
    if temp < cfg["TEMP_CRIT_LOW"]:
        return "CRITICAL", f"temp {temp} < {cfg['TEMP_CRIT_LOW']}"
    if temp >= cfg["TEMP_CRIT_HIGH"]:
        return "CRITICAL", f"temp {temp} >= {cfg['TEMP_CRIT_HIGH']}"

    active_alert = prev_state in ("WARNING", "CRITICAL")
    hr_high = cfg["HR_MAX"] - HR_HYSTERESIS if active_alert else cfg["HR_MAX"]
    hr_low = cfg["HR_MIN"] + HR_HYSTERESIS if active_alert else cfg["HR_MIN"]
    temp_high = round(cfg["TEMP_MAX"] - TEMP_HYSTERESIS, 2) if active_alert else cfg["TEMP_MAX"]
    temp_low = round(cfg["TEMP_MIN"] + TEMP_HYSTERESIS, 2) if active_alert else cfg["TEMP_MIN"]

    if hr > hr_high:
        return "WARNING", f"hr {hr} > {hr_high}"
    if hr < hr_low:
        return "WARNING", f"hr {hr} < {hr_low}"
    if temp > temp_high:
        return "WARNING", f"temp {temp} > {temp_high}"
    if temp < temp_low:
        return "WARNING", f"temp {temp} < {temp_low}"

    return "NORMAL", "ok"


def build_station_command(beds, muted=False, acked=None):
    acked = acked or set()
    ordered = sorted(
        beds.items(),
        key=lambda item: SEVERITY.get(item[1].get("state", "NORMAL"), 0),
        reverse=True,
    )
    bed_id, info = ordered[0]
    state = info.get("state", "NORMAL")

    if muted or bed_id in acked or state == "NORMAL":
        buzzer = "off"
    elif state == "CRITICAL":
        buzzer = "on"
    elif state == "WARNING":
        buzzer = "beep"
    else:
        buzzer = "slow_beep"

    return {
        "level": state,
        "bed": bed_id,
        "buzzer": buzzer,
    }