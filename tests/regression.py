#!/usr/bin/env python3
"""Automated regression suite for the Alarm Response Integration Lab.

Runs every scenario in parallel, each on its own door number so results
can't interfere, then checks the emails in Mailpit and prints PASS/FAIL.

Usage (from the simulator venv):
  ../simulator/.venv/bin/python regression.py
  ../simulator/.venv/bin/python regression.py --keep-mail   # don't clear Mailpit first

Exit code 0 if all tests pass, 1 otherwise. Total runtime ~50 s.
"""
import argparse
import json
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

HOST = "192.168.18.30"
MAILPIT = f"http://{HOST}:8025/api/v1"
ESC_WINDOW = 30.0      # seconds, must match the escalation timer
TOL = 3.0              # timing tolerance, seconds
SETTLE = 48            # wait this long after start before reading mail

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="regression-suite")


def pub(topic, payload):
    body = payload if isinstance(payload, str) else json.dumps(payload)
    client.publish(topic, body, qos=0).wait_for_publish(5)
    return time.time()


def forced(n, seq=1):
    return pub(f"site/door/{n}/state", {"device_id": f"door-{n}", "type": "door", "state": "forced",
                                         "seq": seq, "ts": datetime.now(timezone.utc).isoformat(), "simulated": True})


def closed(n):
    return pub(f"site/door/{n}/state", {"device_id": f"door-{n}", "type": "door", "state": "closed",
                                         "seq": 1, "ts": datetime.now(timezone.utc).isoformat(), "simulated": True})


def ack(topic_n, body_device="same", omit_id=False):
    payload = {"acked_by": "guard-1", "simulated": True}
    if not omit_id:
        payload["device_id"] = f"door-{topic_n}" if body_device == "same" else body_device
    return pub(f"site/ack/door/{topic_n}", payload)


# ---- scenarios: each runs in its own thread and records send times ----
SENT = {}


def s(name, fn):
    def run():
        SENT[name] = fn()
    return threading.Thread(target=run, name=name)


def tc07_09():                       # door 11: forced, no ack
    return {"forced": [forced(11)]}


def tc08():                          # door 12: closed
    closed(12); return {}


def tc10():                          # door 13: forced, valid ack at +10 s
    t = forced(13); time.sleep(10); ack(13); return {"forced": [t]}


def tc11():                          # door 14 forced, ack for door 15
    t = forced(14); time.sleep(5); ack(15); return {"forced": [t]}


def tc12():                          # doors 16 and 17 forced 2 s apart
    a = forced(16); time.sleep(2); b = forced(17); return {"forced": [a, b]}


def tc13():                          # door 18: forced, ack, forced again
    a = forced(18); time.sleep(5); ack(18); time.sleep(5); b = forced(18, seq=2); return {"forced": [a, b]}


def tc14():                          # door 19: stray ack, then forced
    ack(19); time.sleep(3); return {"forced": [forced(19)]}


def tc15():                          # door 20: ack missing device_id
    t = forced(20); time.sleep(5); ack(20, omit_id=True); return {"forced": [t]}


def tc16():                          # doors 21 + 22, ack on door 21 topic naming door-22
    a = forced(21); b = forced(22); time.sleep(5); ack(21, body_device="door-22"); return {"forced": [a, b]}


def tc02_05():                       # malformed burst, then a valid event must still work (door 23)
    for bad in ['{"state": "forced", "seq": ', "DOOR FORCED", {"state": "exploded", "seq": 1}, {"seq": 2}]:
        pub("site/door/23/state", bad)
    time.sleep(1)
    return {"forced": [forced(23)]}


def mails():
    with urllib.request.urlopen(f"{MAILPIT}/messages?limit=500") as r:
        out = []
        for m in json.load(r)["messages"]:
            created = datetime.fromisoformat(m["Created"].replace("Z", "+00:00")).timestamp()
            out.append({"to": m["To"][0]["Address"], "subject": m["Subject"], "snippet": m["Snippet"], "t": created})
        return out


def find(ms, to, door):
    # Match on the body ("Device: door-N"), which every build includes; the subject
    # only names the door since the DEF-005 fix, and TC-07 checks that separately.
    return sorted([m for m in ms if m["to"] == to and f"Device: door-{door} " in m["snippet"] + " "],
                  key=lambda m: m["t"])


RESULTS = []


def check(tc, desc, ok, detail=""):
    RESULTS.append((tc, desc, ok, detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep-mail", action="store_true")
    a = ap.parse_args()

    if not a.keep_mail:
        urllib.request.urlopen(urllib.request.Request(f"{MAILPIT}/messages", method="DELETE"))
    client.connect(HOST, 1883, keepalive=60)
    client.loop_start()

    scenarios = {"tc07_09": tc07_09, "tc08": tc08, "tc10": tc10, "tc11": tc11, "tc12": tc12,
                 "tc13": tc13, "tc14": tc14, "tc15": tc15, "tc16": tc16, "tc02_05": tc02_05}
    start = time.time()
    threads = [s(k, v) for k, v in scenarios.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print(f"Scenarios sent. Waiting for escalation windows ({SETTLE}s)...")
    time.sleep(max(0, SETTLE - (time.time() - start)))
    ms = mails()
    SD, SUP = "security-desk@lab.local", "supervisor@lab.local"

    def esc_ok(door, after):
        e = find(ms, SUP, door)
        return len(e) == 1 and abs(e[0]["t"] - after - ESC_WINDOW) <= TOL, e

    # TC-07 alert + subject names the door (DEF-005)
    al = find(ms, SD, 11)
    check("TC-07", "forced -> security desk alert < 2 s, subject names door",
          len(al) == 1 and al[0]["t"] - SENT["tc07_09"]["forced"][0] < 2 and "door-11" in al[0]["subject"],
          f"{len(al)} alert(s)" + (f", {al[0]['subject']!r}, +{al[0]['t']-SENT['tc07_09']['forced'][0]:.2f}s" if al else ""))
    ok, e = esc_ok(11, SENT["tc07_09"]["forced"][0])
    check("TC-09", "no ack -> supervisor escalation at ~30 s", ok,
          f"{len(e)} escalation(s)" + (f" at +{e[0]['t']-SENT['tc07_09']['forced'][0]:.1f}s" if e else ""))
    check("TC-08", "closed -> no email", not find(ms, SD, 12) and not find(ms, SUP, 12))
    check("TC-10", "valid ack within window -> no escalation", len(find(ms, SD, 13)) == 1 and not find(ms, SUP, 13))
    ok, e = esc_ok(14, SENT["tc11"]["forced"][0])
    check("TC-11", "ack for other door doesn't cancel (DEF-003)", ok, f"{len(e)} escalation(s)")
    ok16, e16 = esc_ok(16, SENT["tc12"]["forced"][0]); ok17, e17 = esc_ok(17, SENT["tc12"]["forced"][1])
    check("TC-12", "two doors -> two escalations (DEF-004)", ok16 and ok17, f"door-16:{len(e16)} door-17:{len(e17)}")
    ok, e = esc_ok(18, SENT["tc13"]["forced"][1])
    check("TC-13", "re-forced after ack -> escalation ~30 s after 2nd", ok and len(find(ms, SD, 18)) == 2,
          f"{len(find(ms, SD, 18))} alert(s), {len(e)} escalation(s)")
    ok, e = esc_ok(19, SENT["tc14"]["forced"][0])
    check("TC-14", "stray ack doesn't pre-cancel", ok, f"{len(e)} escalation(s)")
    ok, e = esc_ok(20, SENT["tc15"]["forced"][0])
    check("TC-15", "ack without device_id rejected (fail-safe)", ok, f"{len(e)} escalation(s)")
    ok21, _ = esc_ok(21, SENT["tc16"]["forced"][0]); ok22, _ = esc_ok(22, SENT["tc16"]["forced"][1])
    check("TC-16", "mismatched ack topic/payload rejected (DEF-006)", ok21 and ok22)
    check("TC-02..06", "malformed burst doesn't break valid processing", len(find(ms, SD, 23)) == 1)

    client.loop_stop(); client.disconnect()
    print(f"\nRegression run {datetime.now().strftime('%Y-%m-%d %H:%M')}  ({len(ms)} emails in Mailpit)\n")
    for tc, desc, ok, detail in RESULTS:
        print(f"  {'PASS' if ok else 'FAIL'}  {tc:<10} {desc}" + (f"  [{detail}]" if detail else ""))
    failed = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
