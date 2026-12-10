import time
from config import (
    HR_MIN,
    HR_MAX,
    HR_CRIT_LOW,
    HR_CRIT_HIGH,
    TEMP_MIN,
    TEMP_MAX,
    TEMP_CRIT_LOW,
    TEMP_CRIT_HIGH,
    STALE_AFTER_SEC,
)
from rules import classify_bed, build_station_command

limits = {
    "HR_MIN": HR_MIN,
    "HR_MAX": HR_MAX,
    "HR_CRIT_LOW": HR_CRIT_LOW,
    "HR_CRIT_HIGH": HR_CRIT_HIGH,
    "TEMP_MIN": TEMP_MIN,
    "TEMP_MAX": TEMP_MAX,
    "TEMP_CRIT_LOW": TEMP_CRIT_LOW,
    "TEMP_CRIT_HIGH": TEMP_CRIT_HIGH,
}

beds = {
    1: {"hr": None, "temp": None, "call": 0, "last_seen": 0.0, "state": "UNKNOWN", "reason": "no data"},
    2: {"hr": None, "temp": None, "call": 0, "last_seen": 0.0, "state": "UNKNOWN", "reason": "no data"},
    3: {"hr": None, "temp": None, "call": 0, "last_seen": 0.0, "state": "UNKNOWN", "reason": "no data"},
}

muted = False
acked_beds = set()


def update_beds(now):
    for bed_id, bed in beds.items():
        if bed["last_seen"] == 0.0 or (now - bed["last_seen"]) > STALE_AFTER_SEC:
            bed["state"] = "UNKNOWN"
            bed["reason"] = "stale data"
            continue

        state, reason = classify_bed(
            hr=bed["hr"],
            temp=bed["temp"],
            call_pressed=bool(bed["call"]),
            limits=limits,
            prev_state=bed["state"],
        )
        if state == "NORMAL" and bed_id in acked_beds:
            acked_beds.remove(bed_id)

        bed["state"] = state
        bed["reason"] = reason


def loop(mqtt_client=None):
    last_cmd = None
    last_publish = 0.0

    while True:
        now = time.time()
        update_beds(now)
        cmd = build_station_command(beds, muted=muted, acked=acked_beds)

        if mqtt_client and (cmd != last_cmd or (now - last_publish) >= 2.0):
            mqtt_client.publish_station_cmd(cmd)
            last_cmd = cmd
            last_publish = now

        time.sleep(1.0)


if __name__ == "__main__":
    t = time.time()
    beds[1].update({"hr": 72, "temp": 36.8, "call": 0, "last_seen": t})
    beds[2].update({"hr": 105, "temp": 37.0, "call": 0, "last_seen": t})
    beds[3].update({"hr": 78, "temp": 36.6, "call": 0, "last_seen": t})

    update_beds(t)
    print(beds[2]["state"], beds[2]["reason"])

    beds[2]["hr"] = 98
    update_beds(t)
    print(beds[2]["state"], beds[2]["reason"])

    beds[2]["hr"] = 94
    update_beds(t)
    print(beds[2]["state"], beds[2]["reason"])