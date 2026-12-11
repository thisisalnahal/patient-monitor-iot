
import json

TOKEN = "change_me_123"     

limits = {"HR_HIGH": 100, "TEMP_HIGH": 37.5}

muted_beds = []

ALLOWED_COMMANDS = ["limits", "ack"]

ALLOWED_LIMITS = {
    "HR_HIGH": (80, 160),
    "TEMP_HIGH": (37.0, 40.0),
}


def accept(command, reason):
    return {"command": command, "result": "accepted", "reason": reason}


def reject(command, reason):
    return {"command": command, "result": "rejected", "reason": reason}


def handle_limits(data):
    param = data.get("param")       
    value = data.get("value")        

    if param not in ALLOWED_LIMITS:
        return reject("limits", "param not allowed")

    if not isinstance(value, (int, float)):
        return reject("limits", "value must be a number")

    low, high = ALLOWED_LIMITS[param]
    if value < low or value > high:
        return reject("limits", "value out of range (" + str(low) + " to " + str(high) + ")")

    limits[param] = value            
    return accept("limits", param + " set to " + str(value))



def handle_ack(data):
    bed = data.get("bed")

    if bed not in (1, 2, 3):
        return reject("ack", "bed must be 1, 2 or 3")

    if data.get("mute", True):      
        if bed not in muted_beds:
            muted_beds.append(bed)
        return accept("ack", "bed " + str(bed) + " muted")
    else:                           
        if bed in muted_beds:
            muted_beds.remove(bed)
        return accept("ack", "bed " + str(bed) + " unmuted")


def handle_command(command, payload_text):
    if command not in ALLOWED_COMMANDS:
        return reject(command, "command not allowed")

    try:
        data = json.loads(payload_text)
    except Exception:
        return reject(command, "invalid JSON")

    if not isinstance(data, dict):
        return reject(command, "payload must be a JSON object")

    if data.get("token") != TOKEN:
        return reject(command, "bad or missing token")

    if command == "limits":
        return handle_limits(data)
    else:
        return handle_ack(data)



if __name__ == "__main__":
    t = TOKEN
    tests = [
        ("valid limit HR_HIGH=110", "limits", '{"token":"' + t + '","param":"HR_HIGH","value":110}', "accepted"),
        ("value out of range 5000", "limits", '{"token":"' + t + '","param":"HR_HIGH","value":5000}', "rejected"),
        ("missing token", "limits", '{"param":"HR_HIGH","value":110}', "rejected"),
        ("wrong token", "limits", '{"token":"abc","param":"HR_HIGH","value":110}', "rejected"),
        ("command not allowed", "reboot", '{"token":"' + t + '"}', "rejected"),
        ("valid ack bed 3", "ack", '{"token":"' + t + '","bed":3}', "accepted"),
        ("invalid bed 9", "ack", '{"token":"' + t + '","bed":9}', "rejected"),
        ("broken JSON", "limits", "hello", "rejected"),
    ]

    for name, command, payload, expected in tests:
        result = handle_command(command, payload)
        mark = "PASS" if result["result"] == expected else "FAIL"
        print(mark, "|", name, "->", result["result"], "-", result["reason"])

    print("limits now:", limits)
    print("muted beds:", muted_beds)
