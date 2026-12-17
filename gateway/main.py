# main.py - the GATEWAY (its own ESP32 project, MicroPython).
#
# What it does (the course asks for Sense -> Decide -> Act):
#   1. subscribes to the vitals / call buttons / node status of every bed
#   2. validates the data (bad JSON, impossible values, stale data -> UNKNOWN)
#   3. DECIDES the state of each bed with rules.py (+ hysteresis) and says WHY
#   4. tells the nurse station (Node C) what to light / sound
#   5. accepts browser commands (limits / ack / reset) after validating them
#
# Files: config.py rules.py history.py commands.py mqtt_layer.py main.py

import json

import commands
import mqtt_layer as ml
from config import (
    BED_IDS, NODE_BEDS, KNOWN_NODES, DEFAULT_LIMITS, PREFIX, TOKEN,
    STALE_AFTER_MS, CALL_HOLD_MS, STATION_HEARTBEAT_MS, REPORT_EVERY_MS,
    PRINT_EVERY_MS, WIFI_SSID, WIFI_PASSWORD,
)
from history import History, build_report
from rules import SEVERITY, classify_bed, build_station_command
from mqtt_layer import Outbox, ticks_diff, ticks_add


def new_bed():
    return {
        "hr": None, "temp": None,
        "last_seen": None,        # ms of the last message from this bed
        "call_until": None,       # ms until the call button keeps the bed CRITICAL
        "fault": None,            # reason of the last REJECTED message (-> UNKNOWN)
        "state": "UNKNOWN", "reason": "no data yet",
        "age_s": None,
    }


class Gateway:
    """All the state + decisions. Has no hardware code, so it is easy to test."""

    def __init__(self):
        self.limits = dict(DEFAULT_LIMITS)
        self.beds = {b: new_bed() for b in BED_IDS}
        self.muted = {}                 # bed -> severity when the nurse pressed ack
        self.node_online = {}
        self.history = History(BED_IDS)
        self.outbox = Outbox()
        self.rejected = 0
        self._last_station = None
        self._last_station_t = None
        self._last_report_t = None
        self._changed = True            # something changed -> send a fresh report
        self._publish_limits()

    # ------------------------------------------------------------------ input
    def on_message(self, topic_b, payload, now):
        """Called for every MQTT message. Only stores data - no publishing here."""
        try:
            topic = topic_b.decode() if isinstance(topic_b, bytes) else topic_b
            start = PREFIX + "/"
            if not topic.startswith(start):
                return
            parts = topic[len(start):].split("/")

            if len(parts) == 3 and parts[0] == "bed" and parts[2] == "vitals":
                self._on_vitals(parts[1], payload, now)
            elif len(parts) == 3 and parts[0] == "bed" and parts[2] == "call":
                self._on_call(parts[1], payload, now)
            elif len(parts) == 2 and parts[1] == "status" and parts[0] in KNOWN_NODES:
                self._on_node_status(parts[0], payload)
            elif len(parts) == 2 and parts[0] == "cmd" and parts[1] in commands.ALLOWED_COMMANDS:
                self._on_command(parts[1], payload)
            # anything else (our own outputs, other topics) is ignored
        except Exception as e:             # a bad message must never crash the gateway
            self._reject("internal error: %s" % e)

    def _reject(self, why):
        self.rejected += 1
        print("[REJECTED]", why)
        self._log("rejected: " + why)

    def _on_vitals(self, bed_text, payload, now):
        bed_id = ml.bed_from_topic(bed_text, BED_IDS)
        if bed_id is None:
            return self._reject("vitals for unknown bed '%s'" % bed_text)
        hr, temp, err = ml.parse_vitals(payload, bed_id)
        bed = self.beds[bed_id]
        bed["last_seen"] = now                       # the node is alive
        if err:                                       # damaged message -> UNKNOWN now
            bed["hr"], bed["temp"], bed["fault"] = None, None, err
            return self._reject("bed %d: %s" % (bed_id, err))
        bed["hr"], bed["temp"], bed["fault"] = hr, temp, None
        self.evaluate(now)
        self.history.add(bed_id, hr, temp, bed["state"])

    def _on_call(self, bed_text, payload, now):
        bed_id = ml.bed_from_topic(bed_text, BED_IDS)
        if bed_id is None:
            return self._reject("call for unknown bed '%s'" % bed_text)
        pressed, err = ml.parse_call(payload, bed_id)
        if err:
            return self._reject("bed %d call: %s" % (bed_id, err))
        self.beds[bed_id]["call_until"] = ticks_add(now, CALL_HOLD_MS)
        print("[CALL] bed %d pressed the call button" % bed_id)
        self.evaluate(now)

    def _on_node_status(self, node, payload):
        status = ml.parse_node_status(payload)
        if status is None:
            return self._reject("bad status from %s" % node)
        self.node_online[node] = (status == "online")
        print("[NODE] %s is %s" % (node, status))
        if status == "offline":                       # last-will: its beds are blind now
            for b in NODE_BEDS.get(node, ()):
                self.beds[b]["last_seen"] = None
        self._changed = True

    def _on_command(self, name, payload):
        if len(payload) > ml.MAX_PAYLOAD_BYTES:
            result, action = commands.reject(name, "payload too large"), None
        else:
            try:
                text = payload.decode("utf-8")
            except Exception:
                text = ""
            result, action = commands.handle_command(name, text, self.limits, TOKEN, BED_IDS)
        if action:
            self._apply(action)
        print("[CMD]", result["command"], result["result"], "-", result["reason"])
        self.outbox.queue(ml.T_RESULT, json.dumps(result), coalesce=False)

    def _apply(self, action):
        kind = action[0]
        if kind == "limits":
            self.limits[action[1]] = action[2]
            self._publish_limits()
        elif kind == "mute":
            _, bed_id, mute = action
            if mute:
                self.muted[bed_id] = SEVERITY[self.beds[bed_id]["state"]]
            else:
                self.muted.pop(bed_id, None)
        elif kind == "reset":
            self.limits = dict(DEFAULT_LIMITS)
            self.muted = {}
            self._publish_limits()
        self._changed = True

    # --------------------------------------------------------------- decisions
    def evaluate(self, now):
        """Decide the state of every bed. Called often; only changes are announced."""
        for bed_id, bed in self.beds.items():
            if bed["last_seen"] is None:
                bed["age_s"] = None
            else:
                bed["age_s"] = ticks_diff(now, bed["last_seen"]) // 1000

            call_active = (bed["call_until"] is not None
                           and ticks_diff(bed["call_until"], now) > 0)
            if not call_active:
                bed["call_until"] = None

            if call_active:
                state, reason = classify_bed(bed["hr"], bed["temp"], True, self.limits)
            elif bed["last_seen"] is None:
                state, reason = "UNKNOWN", "no data yet"
            elif ticks_diff(now, bed["last_seen"]) > STALE_AFTER_MS:
                state, reason = "UNKNOWN", "no data for more than %d s (stale)" % (STALE_AFTER_MS // 1000)
            elif bed["fault"]:
                state, reason = "UNKNOWN", "bad message: " + bed["fault"]
            else:
                state, reason = classify_bed(bed["hr"], bed["temp"], False,
                                             self.limits, bed["state"])

            if (state, reason) != (bed["state"], bed["reason"]):
                self._announce(bed_id, bed["state"], state, reason)
                bed["state"], bed["reason"] = state, reason
                self._queue_bed_status(bed_id)
                self._changed = True

        for b in list(self.muted):                    # a recovered bed un-mutes itself
            if self.beds[b]["state"] == "NORMAL":
                del self.muted[b]
                self._changed = True

    def _announce(self, bed_id, old, new, reason):
        if old == new:
            line = "bed %d: still %s (%s)" % (bed_id, new, reason)
        else:
            line = "bed %d: %s -> %s (%s)" % (bed_id, old, new, reason)
        print("[DECISION]", line)
        self._log(line)

    # ------------------------------------------------------------------ output
    def _log(self, text):
        self.outbox.queue(ml.T_LOG, json.dumps({"log": text}), coalesce=False)

    def _queue_bed_status(self, bed_id):
        bed = self.beds[bed_id]
        msg = {"bed_id": bed_id, "status": bed["state"], "reason": bed["reason"]}
        self.outbox.queue(ml.bed_status_topic(bed_id), json.dumps(msg), retain=True)

    def _publish_limits(self):
        self.outbox.queue(ml.T_LIMITS, json.dumps(self.limits), retain=True)

    def tick(self, now):
        """Run the rules and queue what must be published. Call it in the main loop."""
        self.evaluate(now)

        cmd = build_station_command(self.beds, self.muted)
        heartbeat_due = (self._last_station_t is None
                         or ticks_diff(now, self._last_station_t) >= STATION_HEARTBEAT_MS)
        if cmd != self._last_station or heartbeat_due:
            self.outbox.queue(ml.T_STATION, json.dumps(cmd))
            self._last_station = cmd
            self._last_station_t = now

        report_due = (self._last_report_t is None
                      or ticks_diff(now, self._last_report_t) >= REPORT_EVERY_MS)
        if self._changed or report_due:
            report = {"report": build_report(self.beds, self.history)}
            self.outbox.queue(ml.T_REPORT, json.dumps(report))
            self._last_report_t = now
            self._changed = False

    def print_table(self):
        print("---- bed | state    | hr  | temp | reason")
        for b in sorted(self.beds):
            bed = self.beds[b]
            print("     %d   | %-8s | %s | %s | %s" % (b, bed["state"], bed["hr"], bed["temp"], bed["reason"]))


# ------------------------------------------------------------------------ run
def connect_wifi():
    import network
    import time
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("Connecting to Wi-Fi...")
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        while not wlan.isconnected():
            time.sleep(0.2)
    print("Wi-Fi connected:", wlan.ifconfig()[0])


def run():
    import time
    gw = Gateway()

    def on_msg(topic, payload):
        gw.on_message(topic, payload, ml.ticks_ms())

    layer = ml.MqttLayer("gw-" + PREFIX.replace("/", "-"), on_msg)
    while True:                                       # keep trying until the broker answers
        try:
            connect_wifi()
            layer.connect()
            break
        except OSError as e:
            print("[mqtt] cannot connect yet:", e, "- retry in 2 s")
            time.sleep(2)
    last_print = ml.ticks_ms()

    while True:
        try:
            layer.poll()
            now = ml.ticks_ms()
            gw.tick(now)
            layer.send(gw.outbox.due(now))
            if ticks_diff(now, last_print) >= PRINT_EVERY_MS:
                gw.print_table()
                last_print = now
        except OSError as e:                          # Wi-Fi / broker lost -> reconnect
            print("[mqtt] connection problem:", e, "- reconnecting in 2 s")
            time.sleep(2)
            try:
                connect_wifi()
                layer.connect()
            except OSError:
                pass
        time.sleep_ms(50)


if __name__ == "__main__":
    run()
