"""Automatic tests of the Gateway logic (no Wokwi needed).

Run:   python3 tests/test_gateway.py
Every line prints  PASS/FAIL | input | expected | actual  -> copy it to the test table.
It drives the real Gateway class with fake MQTT messages and a fake clock.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gateway"))

import main as gwmain                 # noqa: E402
import mqtt_layer as ml              # noqa: E402
from config import PREFIX, TOKEN, DEFAULT_LIMITS   # noqa: E402
from rules import classify_bed       # noqa: E402

results = []


def check(name, given, expected, actual, ok):
    results.append((ok, name, given, expected, actual))
    print("%s | %s | in: %s | expected: %s | actual: %s" % ("PASS" if ok else "FAIL", name, given, expected, actual))


def new_gateway():
    return gwmain.Gateway(), 100000          # gateway + fake clock (ms)


def send(gw, suffix, payload, now):
    if not isinstance(payload, (bytes, str)):
        payload = json.dumps(payload)
    if isinstance(payload, str):
        payload = payload.encode()
    gw.on_message((PREFIX + "/" + suffix).encode(), payload, now)


def vitals(gw, bed, hr, temp, now):
    send(gw, "bed/%d/vitals" % bed, {"bed_id": bed, "hr": hr, "temp": temp}, now)


def station(gw, now):
    """Run one gateway cycle and return the last station/cmd message."""
    gw.tick(now)
    msgs = [m for m in gw.outbox.due(now) if m[0] == ml.T_STATION]
    return json.loads(msgs[-1][1]) if msgs else None


def result_of(gw, now):
    msgs = [m for m in gw.outbox.due(now) if m[0] == ml.T_RESULT]
    return json.loads(msgs[-1][1]) if msgs else None


def cmd(name, **fields):
    fields.setdefault("token", TOKEN)
    return json.dumps(fields)


# ---------------------------------------------------------------- the 8 acceptance tests
def test_1_normal():
    gw, t = new_gateway()
    vitals(gw, 1, 72, 36.8, t)
    s = station_state(gw, t, 1)
    check("T1 normal values", "bed1 hr=72 temp=36.8", "NORMAL, green, buzzer off",
          "%s, %s, buzzer %s" % s, s == ("NORMAL", "green", "off"))


def station_state(gw, now, bed):
    """(state of bed, led, buzzer) while the other two beds are kept healthy."""
    for b in (1, 2, 3):
        if b != bed:
            vitals(gw, b, 75, 36.7, now)
    st = station(gw, now)
    return gw.beds[bed]["state"], st["led"], st["buzzer"]


def test_2_warning():
    gw, t = new_gateway()
    vitals(gw, 2, 118, 38.4, t)
    s = station_state(gw, t, 2)
    check("T2 warning range", "bed2 hr=118 temp=38.4", "WARNING, yellow, buzzer beep",
          "%s, %s, buzzer %s" % s, s == ("WARNING", "yellow", "beep"))


def test_3_critical():
    gw, t = new_gateway()
    vitals(gw, 1, 135, 36.8, t)
    s = station_state(gw, t, 1)
    check("T3 critical range", "bed1 hr=135", "CRITICAL, red, buzzer on",
          "%s, %s, buzzer %s" % s, s == ("CRITICAL", "red", "on"))


def test_4_call_button():
    gw, t = new_gateway()
    vitals(gw, 3, 72, 36.8, t)
    send(gw, "bed/3/call", {"bed_id": 3, "pressed": 1}, t)
    s = station_state(gw, t, 3)
    check("T4 call button", "bed3 normal vitals + call pressed", "CRITICAL (reason: call button)",
          "%s, reason=%s" % (s[0], gw.beds[3]["reason"]), s[0] == "CRITICAL" and "call" in gw.beds[3]["reason"])
    # the call also wins over bad data, and expires after CALL_HOLD_MS
    vitals(gw, 3, 999, 36.8, t + 1000)
    gw.evaluate(t + 1000)
    check("T4b call beats bad data", "call + hr=999", "CRITICAL", gw.beds[3]["state"], gw.beds[3]["state"] == "CRITICAL")
    vitals(gw, 3, 72, 36.8, t + 11000)
    gw.evaluate(t + 11000)
    check("T4c call expires", "11 s later, vitals normal", "NORMAL", gw.beds[3]["state"], gw.beds[3]["state"] == "NORMAL")


def test_5_stale():
    gw, t = new_gateway()
    for b in (1, 2, 3):
        vitals(gw, b, 75, 36.7, t)
    gw.evaluate(t)
    for i in range(1, 5):                     # beds 1 and 2 keep publishing, bed 3 stops
        vitals(gw, 1, 75, 36.7, t + i * 2000)
        vitals(gw, 2, 75, 36.7, t + i * 2000)
        if i == 2:                            # at +4 s bed 3 has been silent for 4 s only
            gw.evaluate(t + 4000)
            check("T5a silent 4 s", "bed3 silent for 4 s", "still NORMAL (below 6 s)", gw.beds[3]["state"],
                  gw.beds[3]["state"] == "NORMAL")
    gw.evaluate(t + 8000)
    check("T5 bed stops sending", "bed3 silent for 8 s", "bed3 UNKNOWN (not NORMAL), beds 1-2 NORMAL",
          "bed3=%s (%s), bed1=%s" % (gw.beds[3]["state"], gw.beds[3]["reason"], gw.beds[1]["state"]),
          gw.beds[3]["state"] == "UNKNOWN" and gw.beds[1]["state"] == "NORMAL")


def test_6_bad_data():
    gw, t = new_gateway()
    vitals(gw, 1, 75, None, t)                        # sensor failed -> null
    gw.evaluate(t)
    a = (gw.beds[1]["state"], gw.beds[1]["reason"])
    check("T6a null temperature", "temp=null", "UNKNOWN + reason", "%s / %s" % a, a[0] == "UNKNOWN" and "temperature" in a[1])

    send(gw, "bed/2/vitals", "{broken json", t)       # damaged JSON
    gw.evaluate(t)
    b = (gw.beds[2]["state"], gw.beds[2]["reason"])
    check("T6b broken JSON", "{broken json", "UNKNOWN + reason (rejected)", "%s / %s" % b,
          b[0] == "UNKNOWN" and "JSON" in b[1])

    vitals(gw, 3, 999, 36.8, t)                       # impossible value
    gw.evaluate(t)
    c = (gw.beds[3]["state"], gw.beds[3]["reason"])
    check("T6c hr=999", "hr=999", "UNKNOWN (impossible value)", "%s / %s" % c, c[0] == "UNKNOWN" and "impossible" in c[1])

    vitals(gw, 1, 75, "abc", t + 100)                 # wrong type
    gw.evaluate(t + 100)
    check("T6d text instead of number", 'temp="abc"', "UNKNOWN", gw.beds[1]["state"], gw.beds[1]["state"] == "UNKNOWN")

    send(gw, "bed/1/vitals", {"bed_id": 2, "hr": 80, "temp": 36.5}, t + 200)   # wrong bed id
    gw.evaluate(t + 200)
    check("T6e bed mix-up", "topic bed/1 but bed_id=2", "rejected -> bed1 UNKNOWN", gw.beds[1]["state"],
          gw.beds[1]["state"] == "UNKNOWN" and gw.rejected >= 1)


def test_7_valid_command():
    gw, t = new_gateway()
    vitals(gw, 1, 105, 36.8, t)
    gw.evaluate(t)
    before = gw.beds[1]["state"]
    send(gw, "cmd/limits", cmd("limits", param="HR_MAX", value=110), t)
    gw.evaluate(t + 10)
    r = result_of(gw, t + 10)
    check("T7 valid command", "HR_MAX=110 with correct token", "accepted, bed1 hr=105 WARNING -> NORMAL",
          "%s, bed1 %s -> %s" % (r["result"], before, gw.beds[1]["state"]),
          r["result"] == "accepted" and before == "WARNING" and gw.beds[1]["state"] == "NORMAL")


def test_8_rejected_commands():
    cases = [
        ("wrong token", "limits", json.dumps({"token": "abc", "param": "HR_MAX", "value": 110}), "token"),
        ("no token", "limits", json.dumps({"param": "HR_MAX", "value": 110}), "token"),
        ("value 5000", "limits", cmd("limits", param="HR_MAX", value=5000), "range"),
        ("unknown param", "limits", cmd("limits", param="HR_BOOM", value=100), "param"),
        ("text value", "limits", cmd("limits", param="HR_MAX", value="high"), "number"),
        ("overlapping limits", "limits", cmd("limits", param="HR_MAX", value=130), "overlap"),
        ("bad bed", "ack", cmd("ack", bed=9), "bed"),
        ("broken JSON", "limits", "hello", "JSON"),
    ]
    for name, c, payload, word in cases:
        gw, t = new_gateway()
        before = dict(gw.limits)
        send(gw, "cmd/" + c, payload, t)
        r = result_of(gw, t)
        ok = r["result"] == "rejected" and word in r["reason"] and gw.limits == before
        check("T8 " + name, payload[:40], "rejected (" + word + "), nothing changed", "%s: %s" % (r["result"], r["reason"]), ok)
    gw, t = new_gateway()
    send(gw, "cmd/reboot", cmd("reboot"), t)         # not a topic we listen to -> ignored, no effect
    check("T8 command not in whitelist", "cmd/reboot", "ignored", "no result published", result_of(gw, t) is None)
    r = commands_direct("reboot")
    check("T8 whitelist (direct)", "name=reboot", "rejected: command not allowed", r["reason"], r["reason"] == "command not allowed")


def commands_direct(name):
    import commands
    return commands.handle_command(name, cmd(name), dict(DEFAULT_LIMITS), TOKEN, (1, 2, 3))[0]


# ---------------------------------------------------------------- extra behaviours
def test_hysteresis():
    seq = [(98, "NORMAL"), (101, "WARNING"), (98, "WARNING"), (96, "WARNING"), (94, "NORMAL"), (98, "NORMAL")]
    state, out = "NORMAL", []
    for hr, _ in seq:
        state, _r = classify_bed(hr, 36.8, False, DEFAULT_LIMITS, state)
        out.append(state)
    expected = [e for _, e in seq]
    check("H hysteresis", "hr 98,101,98,96,94,98", " ".join(expected), " ".join(out), out == expected)


def test_ack_keeps_state():
    gw, t = new_gateway()
    for b in (1, 2, 3):
        vitals(gw, b, 75, 36.7, t)
    vitals(gw, 2, 140, 36.7, t)
    s1 = station(gw, t)
    send(gw, "cmd/ack", cmd("ack", bed=2, mute=True), t)
    s2 = station(gw, t + 1000)
    ok = (s1["buzzer"] == "on" and s2["buzzer"] == "off" and s2["status"] == "CRITICAL" and s2["led"] == "red")
    check("A ack silences buzzer only", "bed2 CRITICAL then ack", "buzzer off, status/led still CRITICAL/red",
          "buzzer %s, %s/%s" % (s2["buzzer"], s2["status"], s2["led"]), ok)
    vitals(gw, 1, 75, 36.7, t + 2000)
    vitals(gw, 3, 140, 36.7, t + 2000)
    s3 = station(gw, t + 2000)
    check("A another bed still alarms", "bed3 becomes CRITICAL", "buzzer on again", s3["buzzer"], s3["buzzer"] == "on")


def test_node_offline_last_will():
    gw, t = new_gateway()
    for b in (1, 2, 3):
        vitals(gw, b, 75, 36.7, t)
    gw.evaluate(t)
    send(gw, "nodeB/status", b"offline", t + 500)
    gw.evaluate(t + 500)
    check("L last-will", "nodeB/status=offline", "bed3 UNKNOWN at once, bed1 NORMAL",
          "%s / %s" % (gw.beds[3]["state"], gw.beds[1]["state"]),
          gw.beds[3]["state"] == "UNKNOWN" and gw.beds[1]["state"] == "NORMAL")


def test_rate_limit_and_sorting():
    gw, t = new_gateway()
    for b, hr in ((1, 75), (2, 118), (3, 135)):
        vitals(gw, b, hr, 36.7, t)
    gw.tick(t)
    first = [m[0] for m in gw.outbox.due(t)]
    gw.tick(t + 300)
    second = [m[0] for m in gw.outbox.due(t + 300)]            # < 1 s later
    ok = ml.T_STATION in first and ml.T_STATION not in second
    check("R max 1 msg/s per topic", "tick at +0 ms and +300 ms", "station/cmd sent once", "first=%d msgs, second has station=%s" % (len(first), ml.T_STATION in second), ok)
    gw.tick(t + 1500)
    rep = [m for m in gw.outbox.due(t + 1500) if m[0] == ml.T_REPORT]
    rows = json.loads(rep[-1][1])["report"] if rep else None
    if rows is None:
        gw.tick(t + 5000)
        rep = [m for m in gw.outbox.due(t + 5000) if m[0] == ml.T_REPORT]
        rows = json.loads(rep[-1][1])["report"]
    order = [r["bed"] for r in rows]
    check("S report sorted by severity", "beds 1 NORMAL, 2 WARNING, 3 CRITICAL", "[3, 2, 1]", str(order), order == [3, 2, 1])


def test_history_five():
    gw, t = new_gateway()
    for i, hr in enumerate((70, 71, 72, 73, 74, 75, 76)):
        vitals(gw, 1, hr, 36.7, t + i * 2000)
    check("H history keeps last 5", "7 readings", "[72,73,74,75,76]", str(gw.history.hr_values(1)),
          gw.history.hr_values(1) == [72, 73, 74, 75, 76])


def test_oversize():
    gw, t = new_gateway()
    send(gw, "bed/1/vitals", b"x" * 1000, t)
    gw.evaluate(t)
    check("Z oversize payload", "1000 bytes", "rejected -> UNKNOWN", gw.beds[1]["reason"], gw.beds[1]["state"] == "UNKNOWN")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    bad = [r for r in results if not r[0]]
    print("\n%d checks, %d failed" % (len(results), len(bad)))
    sys.exit(1 if bad else 0)
