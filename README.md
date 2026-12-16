# Patient Monitor IoT

A simulated hospital patient monitoring system built with ESP32 nodes on Wokwi, MQTT messaging, and a Python decision gateway.

## Overview

The system monitors three patient beds across two sensor nodes (`Node A` for Bed 1 and Bed 2, and `Node B` for Bed 3), evaluates vitals and call buttons in a central gateway, detects stale or invalid sensor data (`UNKNOWN`), and sends alert commands to a nurse station (`Node C`) as well as supporting browser commands via MQTT.

## Repository Structure

```text
patient-monitor-iot/
├── README.md
├── docs/
├── gateway/
│   ├── config.py
│   ├── rules.py
│   ├── mqtt_layer.py
│   ├── commands.py
│   ├── history.py
│   └── main.py
├── nodeA/
│   └── main.py
├── nodeB/
│   └── main.py
└── nodeC/
    └── main.py

`Node A` for Bed 1 and Bed 2 public link Wokwi : https://wokwi.com/projects/483127798294717441

'Node B' public link Wokwi : https://wokwi.com/projects/483114346762831873