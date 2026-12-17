# config.py - every setting of the Gateway in ONE place.
# Works on the ESP32 (MicroPython) and on a normal PC (for the tests).

# ---- Network ---------------------------------------------------------------
WIFI_SSID = "Wokwi-GUEST"
WIFI_PASSWORD = ""
BROKER = "broker.hivemq.com"
PORT = 1883

# IMPORTANT: the prefix must be UNIQUE to your team and IDENTICAL in
# Node A, Node B, Node C and the Gateway (find & replace in all 4 projects).
PREFIX = "smarthospital/patientmon"

# Secret that every browser command must carry. Change it to your own word.
TOKEN = "secret123"

# ---- System layout ---------------------------------------------------------
BED_IDS = (1, 2, 3)
NODE_BEDS = {"nodeA": (1, 2), "nodeB": (3,)}      # which node owns which bed
KNOWN_NODES = ("nodeA", "nodeB", "nodeC")

# ---- Clinical limits (SIMULATION ONLY - not a medical device) ---------------
DEFAULT_LIMITS = {
    "HR_MIN": 60,          # below  -> WARNING
    "HR_MAX": 100,         # above  -> WARNING
    "HR_CRIT_LOW": 50,     # below  -> CRITICAL
    "HR_CRIT_HIGH": 120,   # above  -> CRITICAL
    "TEMP_MIN": 36.0,
    "TEMP_MAX": 37.5,
    "TEMP_CRIT_LOW": 35.0,
    "TEMP_CRIT_HIGH": 39.0,
}

# Readings outside these ranges are physically impossible -> treated as bad data.
HR_VALID_MIN = 30
HR_VALID_MAX = 220
TEMP_VALID_MIN = 30.0
TEMP_VALID_MAX = 45.0

# Hysteresis: once an alert is active, the value must come back this far
# inside the limit before the alert is released (stops flickering).
HR_HYSTERESIS = 5
TEMP_HYSTERESIS = 0.3

# ---- Timing (milliseconds) -------------------------------------------------
STALE_AFTER_MS = 6000          # no reading for 6 s -> bed becomes UNKNOWN
CALL_HOLD_MS = 10000           # a call-button press keeps the bed CRITICAL for 10 s
MIN_PUBLISH_GAP_MS = 1000      # max 1 message per second per topic (course rule)
STATION_HEARTBEAT_MS = 2000    # re-send the station command so Node C knows we are alive
REPORT_EVERY_MS = 5000         # sorted report every 5 s (or when something changes)
PRINT_EVERY_MS = 5000          # serial table for the demo
MQTT_PING_MS = 10000           # keep-alive ping

# ---- Safety limits on incoming data -----------------------------------------
MAX_PAYLOAD_BYTES = 256        # bigger messages are rejected
HISTORY_SIZE = 5               # last 5 readings kept per bed (bonus)
