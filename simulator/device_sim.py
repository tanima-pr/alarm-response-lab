#!/usr/bin/env python3
"""Simulated field devices for the Alarm Response Integration Lab.

Stands in for a door contact and a panic button until real hardware is used.
Publishes the same MQTT messages a real device would, plus fault-injection
modes a real button can't easily produce.

Examples:
  python device_sim.py door forced
  python device_sim.py door closed
  python device_sim.py panic
  python device_sim.py flood --count 50
  python device_sim.py malformed
  python device_sim.py duplicate
  python device_sim.py ack              # responder acknowledges door 1 alarm
  python device_sim.py watch            # print everything on site/#
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

BROKER = "192.168.18.30"
PORT = 1883
DOOR_TOPIC = "site/door/{id}/state"
PANIC_TOPIC = "site/panic/{id}/press"
ACK_TOPIC = "site/ack/door/{id}"


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def event(device_id, kind, state, seq):
    return {
        "device_id": device_id,
        "type": kind,
        "state": state,
        "seq": seq,
        "ts": now_iso(),
        "simulated": True,
    }


def connect(client_id):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    try:
        client.connect(BROKER, PORT, keepalive=60)
    except OSError as e:
        sys.exit(f"Cannot reach broker {BROKER}:{PORT} ({e}). Is the VM up and `docker compose ps` showing broker Up?")
    client.loop_start()
    return client


def send(client, topic, payload, qos):
    body = payload if isinstance(payload, str) else json.dumps(payload)
    info = client.publish(topic, body, qos=qos)
    info.wait_for_publish(timeout=5)
    print(f"{now_iso()}  -> {topic}  qos={qos}  {body}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=["door", "panic", "flood", "malformed", "duplicate", "ack", "watch"])
    p.add_argument("state", nargs="?", default="forced", help="door state: forced | open | closed")
    p.add_argument("--id", default="1", help="device number (default 1)")
    p.add_argument("--count", type=int, default=20, help="events for flood mode")
    p.add_argument("--qos", type=int, choices=[0, 1], default=0)
    a = p.parse_args()

    client = connect(f"sim-{a.mode}-{a.id}")
    door = DOOR_TOPIC.format(id=a.id)
    panic = PANIC_TOPIC.format(id=a.id)

    if a.mode == "door":
        send(client, door, event(f"door-{a.id}", "door", a.state, 1), a.qos)
    elif a.mode == "panic":
        send(client, panic, event(f"panic-{a.id}", "panic", "pressed", 1), a.qos)
    elif a.mode == "flood":
        start = time.perf_counter()
        for i in range(1, a.count + 1):
            send(client, door, event(f"door-{a.id}", "door", "forced", i), a.qos)
        print(f"Sent {a.count} events in {time.perf_counter() - start:.3f}s")
    elif a.mode == "malformed":
        send(client, door, '{"state": "forced", "seq": ', a.qos)        # truncated JSON
        send(client, door, "DOOR FORCED", a.qos)                         # not JSON
        send(client, door, {"state": "exploded", "seq": 1}, a.qos)      # unknown state
        send(client, door, {"seq": 2}, a.qos)                            # missing state
    elif a.mode == "duplicate":
        e = event(f"door-{a.id}", "door", "forced", 7)
        send(client, door, e, a.qos)
        send(client, door, e, a.qos)                                     # same seq twice
    elif a.mode == "ack":
        send(client, ACK_TOPIC.format(id=a.id),
             {"device_id": f"door-{a.id}", "acked_by": "guard-1", "ts": now_iso(), "simulated": True}, a.qos)
    elif a.mode == "watch":
        client.on_message = lambda c, u, m: print(f"{now_iso()}  <- {m.topic}  {m.payload.decode(errors='replace')}")
        client.subscribe("site/#")
        print(f"Watching site/# on {BROKER}. Ctrl+C to stop.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass

    client.loop_stop()
    client.disconnect()


if __name__ == "__main__":
    main()
