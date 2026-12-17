# commands.py - validates the commands that come from the browser MQTT client.
#
# Topics:   <prefix>/cmd/limits   {"token":"..","param":"HR_MAX","value":110}
#           <prefix>/cmd/ack      {"token":"..","bed":2,"mute":true}
#           <prefix>/cmd/reset    {"token":".."}
#
# handle_command() NEVER changes anything itself. It returns
#     (result, action)
# result -> sent back on <prefix>/cmd/result  (accepted / rejected + reason)
# action -> what the Gateway must apply (or None when rejected)
#
# Security measures (course requirement): secret token, whitelist of command
# names, type + range check on every value, size limit (done in mqtt_layer).

import json

ALLOWED_COMMANDS = ("limits", "ack", "reset")

# parameter -> (lowest allowed value, highest allowed value)
ALLOWED_LIMITS = {
    "HR_MIN": (40, 90),
    "HR_MAX": (80, 160),
    "HR_CRIT_LOW": (30, 70),
    "HR_CRIT_HIGH": (100, 200),
    "TEMP_MIN": (34.0, 37.0),
    "TEMP_MAX": (36.5, 40.0),
    "TEMP_CRIT_LOW": (30.0, 36.0),
    "TEMP_CRIT_HIGH": (37.5, 45.0),
}


def _result(command, ok, reason):
    return {"command": command, "result": "accepted" if ok else "rejected", "reason": reason}


def reject(command, reason):
    return _result(command, False, reason)


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v   # v == v -> not NaN


def _limits_consistent(lim):
    """Low limits must stay below high limits, critical outside warning."""
    return (lim["HR_CRIT_LOW"] < lim["HR_MIN"] < lim["HR_MAX"] < lim["HR_CRIT_HIGH"]
            and lim["TEMP_CRIT_LOW"] < lim["TEMP_MIN"] < lim["TEMP_MAX"] < lim["TEMP_CRIT_HIGH"])


def _do_limits(data, limits):
    param = data.get("param")
    value = data.get("value")
    if param not in ALLOWED_LIMITS:
        return _result("limits", False, "param not allowed"), None
    if not _is_number(value):
        return _result("limits", False, "value must be a number"), None
    low, high = ALLOWED_LIMITS[param]
    if value < low or value > high:
        return _result("limits", False, "value out of range (%s to %s)" % (low, high)), None
    trial = dict(limits)
    trial[param] = value
    if not _limits_consistent(trial):
        return _result("limits", False, "limits would overlap each other"), None
    return _result("limits", True, "%s set to %s" % (param, value)), ("limits", param, value)


def _do_ack(data, bed_ids):
    bed = data.get("bed")
    if isinstance(bed, bool) or bed not in bed_ids:
        return _result("ack", False, "bed must be one of %s" % (list(bed_ids),)), None
    mute = data.get("mute", True)
    if not isinstance(mute, bool):
        return _result("ack", False, "mute must be true or false"), None
    word = "muted" if mute else "unmuted"
    return _result("ack", True, "bed %d buzzer %s" % (bed, word)), ("mute", bed, mute)


def handle_command(name, payload_text, limits, token, bed_ids):
    """Validate one browser command. See the header of this file."""
    if name not in ALLOWED_COMMANDS:
        return _result(name, False, "command not allowed"), None

    try:
        data = json.loads(payload_text)
    except Exception:
        return _result(name, False, "invalid JSON"), None
    if not isinstance(data, dict):
        return _result(name, False, "payload must be a JSON object"), None

    if data.get("token") != token:
        return _result(name, False, "bad or missing token"), None

    if name == "limits":
        return _do_limits(data, limits)
    if name == "ack":
        return _do_ack(data, bed_ids)
    return _result("reset", True, "limits restored, buzzers unmuted"), ("reset",)
