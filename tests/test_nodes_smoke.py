"""Smoke test of the 3 node programs with FAKE hardware (no Wokwi needed).

It checks that the code runs without NameError / typos, publishes on the right
topics, and that Node C reacts to a gateway message.
Run:   python3 tests/test_nodes_smoke.py
"""
import json
import os
import runpy
import sys
import time
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PREFIX = "smarthospital/patientmon"

published = []          # (topic, payload, retain)
subscribed = []
inbox = []              # messages the fake broker will hand to Node C


class Stop(Exception):
    pass


def install_fakes(adc_value=1000, call_pressed_after=None):
    clock = {"ms": 0, "loops": 0}

    def fake_sleep_ms(ms):
        clock["ms"] += ms
        clock["loops"] += 1
        if clock["loops"] > 400:
            raise Stop()

    t = time
    t.ticks_ms = lambda: clock["ms"]
    t.ticks_diff = lambda a, b: a - b
    t.sleep_ms = fake_sleep_ms
    t.sleep = lambda s: fake_sleep_ms(int(s * 1000))

    class Pin:
        IN, OUT, PULL_UP = 0, 1, 2

        def __init__(self, n, mode=None, pull=None):
            self.n = n
            self.v = 1

        def value(self, x=None):
            if x is None:
                if call_pressed_after and self.n == 12 and clock["ms"] > call_pressed_after:
                    return 0
                return self.v
            self.v = x

    class ADC:
        ATTN_11DB = 3

        def __init__(self, pin):
            pass

        def atten(self, a):
            pass

        def read(self):
            return adc_value

    class PWM:
        def __init__(self, pin, freq=0, duty=0):
            self.d = duty

        def duty(self, d=None):
            if d is not None:
                self.d = d

    class I2C:
        def __init__(self, *a, **k):
            pass

    machine = types.ModuleType("machine")
    machine.Pin, machine.ADC, machine.PWM, machine.I2C = Pin, ADC, PWM, I2C

    class WLAN:
        def __init__(self, i):
            pass

        def active(self, x):
            pass

        def isconnected(self):
            return True

        def connect(self, *a):
            pass

        def ifconfig(self):
            return ("10.0.0.2",)

    network = types.ModuleType("network")
    network.WLAN, network.STA_IF = WLAN, 0

    class DHT22:
        def __init__(self, pin):
            pass

        def measure(self):
            pass

        def temperature(self):
            return 36.8

    dht = types.ModuleType("dht")
    dht.DHT22 = DHT22

    class MQTTClient:
        def __init__(self, cid, server, port=1883, keepalive=0):
            self.cb = None

        def set_last_will(self, topic, msg, retain=False, qos=0):
            published.append(("LWT " + topic, msg, retain))

        def set_callback(self, cb):
            self.cb = cb

        def connect(self):
            pass

        def subscribe(self, t):
            subscribed.append(t)

        def publish(self, topic, msg, retain=False, qos=0):
            published.append((topic, msg, retain))

        def check_msg(self):
            while inbox:
                self.cb(*inbox.pop(0))

        def ping(self):
            pass

    umqtt = types.ModuleType("umqtt")
    simple = types.ModuleType("umqtt.simple")
    simple.MQTTClient = MQTTClient
    umqtt.simple = simple

    class Oled:
        def __init__(self, *a):
            self.lines = []

        def fill(self, c):
            self.lines = []

        def text(self, s, x, y):
            self.lines.append(s)

        def show(self):
            screens.append(list(self.lines))

    ssd = types.ModuleType("ssd1306")
    ssd.SSD1306_I2C = Oled

    sys.modules.update({"machine": machine, "network": network, "dht": dht,
                        "umqtt": umqtt, "umqtt.simple": simple, "ssd1306": ssd})
    return clock


screens = []


def run_node(folder, **kw):
    del published[:]
    del subscribed[:]
    install_fakes(**kw)
    try:
        runpy.run_path(os.path.join(ROOT, folder, "main.py"), run_name="__main__")
    except Stop:
        pass


def topics():
    return sorted({p[0] for p in published})


def expect(name, ok, detail=""):
    print("%s | %s %s" % ("PASS" if ok else "FAIL", name, detail))
    return ok


def main():
    all_ok = True

    run_node("nodeA", adc_value=1000)
    t = topics()
    msgs = [json.loads(p[1]) for p in published if p[0].endswith("/vitals") or "/bed/" in p[0] and p[0].endswith("vitals")]
    all_ok &= expect("Node A topics", PREFIX + "/bed/1/vitals" in t and PREFIX + "/bed/2/vitals" in t, str(t))
    all_ok &= expect("Node A payload", msgs and msgs[0]["hr"] == int(30 + 1000 / 4095 * 170) and "bed_id" in msgs[0], str(msgs[:1]))
    lwt = [p for p in published if p[0] == "LWT " + PREFIX + "/nodeA/status"]
    all_ok &= expect("Node A last-will", bool(lwt) and lwt[0][1] == b"offline")

    run_node("nodeA", call_pressed_after=1000)
    calls = [p for p in published if p[0] == PREFIX + "/bed/1/call"]
    all_ok &= expect("Node A call button", len(calls) == 1, "%d call msgs" % len(calls))

    run_node("nodeB", adc_value=2000)
    all_ok &= expect("Node B topics", PREFIX + "/bed/3/vitals" in topics(), str(topics()))
    run_node("nodeB", call_pressed_after=1000)
    all_ok &= expect("Node B call button", any(p[0] == PREFIX + "/bed/3/call" for p in published))

    del inbox[:]
    del screens[:]
    inbox.append((("%s/station/cmd" % PREFIX).encode(),
                  json.dumps({"status": "CRITICAL", "worst_bed": 2, "led": "red", "buzzer": "on", "summary": "1:N 2:C 3:N"}).encode()))
    run_node("nodeC")
    all_ok &= expect("Node C subscribes to station/cmd", PREFIX + "/station/cmd" in subscribed, str(subscribed))
    all_ok &= expect("Node C shows CRITICAL + worst bed", any("CRITICAL" in s and "Worst bed: 2" in s for scr in screens for s in [" ".join(scr)]),
                     str(screens[-1:] ))
    all_ok &= expect("Node C -> gateway lost afterwards", any("GATEWAY LOST" in " ".join(scr) for scr in screens), "")

    print("\nALL OK" if all_ok else "\nSOMETHING FAILED")
    sys.exit(0 if all_ok else 1)


main()
