# Node C - Nurse station (ESP32 + MicroPython, Wokwi)
# Job: OBEY. It receives the gateway's decision on <prefix>/station/cmd and shows it:
#   3 LEDs (green/yellow/red), a buzzer and an OLED screen.
# It does NOT decide anything itself. If the gateway goes silent it shows UNKNOWN.
import json
import time
import network
from machine import Pin, PWM, I2C
import ssd1306
from umqtt.simple import MQTTClient

WIFI_SSID = "Wokwi-GUEST"
WIFI_PASSWORD = ""
BROKER = "broker.hivemq.com"
CLIENT_ID = "esp32-nodeC-station"

# Must be IDENTICAL in all four projects and UNIQUE to your team.
PREFIX = "smarthospital/patientmon"
TOPIC_CMD = PREFIX + "/station/cmd"
TOPIC_STATUS = PREFIX + "/nodeC/status"

GATEWAY_TIMEOUT_MS = 8000       # gateway sends every 2 s; silence for 8 s = lost

VALID_STATES = ("NORMAL", "WARNING", "CRITICAL", "UNKNOWN")
VALID_BUZZER = ("off", "on", "beep", "slow_beep")

# Hardware
green = Pin(25, Pin.OUT)
yellow = Pin(26, Pin.OUT)
red = Pin(27, Pin.OUT)
buzzer = PWM(Pin(14), freq=2000, duty=0)
i2c = I2C(0, scl=Pin(22), sda=Pin(21))
oled = ssd1306.SSD1306_I2C(128, 64, i2c)

# What is shown right now
status = "UNKNOWN"
worst_bed = "-"
buzzer_mode = "slow_beep"
summary = "waiting..."
last_msg = None                  # ms of the last station/cmd
changed = True
gateway_lost = False


def set_buzzer(on):
    """Works on old and new MicroPython versions."""
    try:
        buzzer.duty(512 if on else 0)
    except AttributeError:
        buzzer.duty_u16(32768 if on else 0)


def on_message(topic, msg):
    """Runs when station/cmd arrives. Bad messages are ignored, never fatal."""
    global status, worst_bed, buzzer_mode, summary, last_msg, changed
    try:
        data = json.loads(msg.decode())
        new_status = data["status"]
        if new_status not in VALID_STATES:
            raise ValueError("bad status")
        new_buzzer = data.get("buzzer", "off")
        if new_buzzer not in VALID_BUZZER:
            new_buzzer = "slow_beep"
        new = (new_status, str(data.get("worst_bed", "-")), new_buzzer, str(data.get("summary", "")))
        if new != (status, worst_bed, buzzer_mode, summary):
            status, worst_bed, buzzer_mode, summary = new
            changed = True
        last_msg = time.ticks_ms()
        print("Got:", status, "bed", worst_bed, "buzzer", buzzer_mode, summary)
    except Exception:
        print("Bad message ignored")


def check_gateway():
    """No message for a long time -> show UNKNOWN instead of a stale 'all fine'."""
    global status, worst_bed, buzzer_mode, summary, changed, gateway_lost
    silent = last_msg is None or time.ticks_diff(time.ticks_ms(), last_msg) > GATEWAY_TIMEOUT_MS
    if silent and not gateway_lost:
        gateway_lost = True
        status, worst_bed, buzzer_mode, summary = "UNKNOWN", "-", "slow_beep", "GATEWAY LOST"
        changed = True
    elif not silent:
        gateway_lost = False


def update_outputs():
    """LEDs and buzzer patterns, refreshed every loop."""
    now = time.ticks_ms()
    g = y = r = 0
    if status == "NORMAL":
        g = 1
    elif status == "WARNING":
        y = 1
    elif status == "CRITICAL":
        r = 1
    else:                                   # UNKNOWN: yellow blinks
        y = 1 if (now // 500) % 2 == 1 else 0

    sound = False
    if buzzer_mode == "on":
        sound = True                        # continuous
    elif buzzer_mode == "beep":
        sound = now % 1000 < 300            # short beeps
    elif buzzer_mode == "slow_beep":
        sound = now % 3000 < 200            # rare, different beep

    green.value(g)
    yellow.value(y)
    red.value(r)
    set_buzzer(sound)


def show_screen():
    oled.fill(0)
    oled.text("NURSE STATION", 0, 0)
    if worst_bed == "ALL" and status == "NORMAL":
        oled.text("All Beds Normal", 0, 14)
    else:
        oled.text("Worst bed: " + worst_bed, 0, 14)
    oled.text(status, 0, 28)
    oled.text(summary[:16], 0, 42)
    if status != "NORMAL" and buzzer_mode == "off":
        oled.text("(sound muted)", 0, 54)
    oled.show()


def connect_all():
    wifi = network.WLAN(network.STA_IF)
    wifi.active(True)
    if not wifi.isconnected():
        wifi.connect(WIFI_SSID, WIFI_PASSWORD)
        while not wifi.isconnected():
            time.sleep(0.5)
    print("WiFi OK")
    client = MQTTClient(CLIENT_ID, BROKER, keepalive=30)
    client.set_last_will(TOPIC_STATUS, b"offline", retain=True)
    client.set_callback(on_message)
    client.connect()
    client.subscribe(TOPIC_CMD)
    client.publish(TOPIC_STATUS, b"online", retain=True)
    print("MQTT OK")
    return client


def main():
    global changed
    client = connect_all()
    last_ping = time.ticks_ms()
    while True:
        try:
            client.check_msg()
            if time.ticks_diff(time.ticks_ms(), last_ping) > 10000:
                client.ping()
                last_ping = time.ticks_ms()
        except OSError as e:
            print("MQTT error:", e, "- reconnecting")
            time.sleep(2)
            try:
                client = connect_all()
            except OSError:
                pass
        check_gateway()
        update_outputs()
        if changed:
            show_screen()
            changed = False
        time.sleep_ms(50)


main()
