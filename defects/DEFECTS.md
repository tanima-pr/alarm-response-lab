# Defect log

Jira-ready. Environment for all: see [ENVIRONMENT.md](../ENVIRONMENT.md); Node-RED 3.1.9 (Node 16.20.2), Mosquitto 2.0.18, Mailpit v1.20.0, events from `simulator/device_sim.py` (simulated).

---

## DEF-001: Malformed door event is silently dropped
**Severity:** High · **Priority:** P1 · **Status:** Fixed, verified
**Component:** Ingest (`door events` MQTT node)

**Steps to reproduce**
1. Deploy flow without a catch node on `door events`.
2. `python device_sim.py malformed`

**Expected:** Unparseable messages from a door sensor are routed to error handling and visible to an operator (fail-safe).
**Actual:** Truncated JSON and the string `DOOR FORCED` raise "Failed to parse JSON string" in the debug sidebar only; the message is discarded. Error shows `string[27]` with no device or payload.
**Fix:** `catch` node scoped to `door events` → `invalid event`.
**Verification:** Rerun `malformed`; both messages reach `invalid event` with `msg.error`. Regression: valid `forced` still reaches `debug 1`.
**Evidence:** test observations in chat log; screenshot not captured (add one on next rerun)

---

## DEF-002: Events with unknown or missing `state` are accepted as valid
**Severity:** High · **Priority:** P1 · **Status:** Fixed, verified
**Component:** Validation

**Steps:** `python device_sim.py malformed` (cases `{"state":"exploded"}` and `{"seq":2}`).
**Expected:** Rejected and routed to invalid-event handling.
**Actual:** Passed downstream as normal objects.
**Fix:** `validate state` switch: `forced` / `open` / `closed`, otherwise → `invalid event`.
**Verification:** Rerun; both reach `invalid event`.

---

## DEF-003: Acknowledging one door cancels another door's escalation
**Severity:** Critical · **Priority:** P1 · **Status:** Fixed, verified
**Component:** Escalation (`escalation timer` trigger, `cancel timer`)

**Steps to reproduce**
1. Clear Mailpit.
2. `python device_sim.py door forced --id 1`
3. Within 30 s: `python device_sim.py ack --id 2`
4. Wait 35 s and check Mailpit.

**Expected:** Door 1 escalates to supervisor at ~30 s; the ack for door 2 has no effect on door 1.
**Actual:** No escalation for door 1. The door-2 ack reset the single shared timer.
**Impact:** A forced door can go unescalated because a guard acknowledged a different alarm.
**Likely cause:** Trigger node handles all messages as one stream (`bytopic: all`); ack does not carry or match the door ID.
**Evidence:** `evidence/phase3/escalation-test-runs.txt` (T1)
**Fix:** Timer keyed per door: `key by door` sets `msg.topic = payload.device_id` on alarms; `cancel timer` sets the same key on acks; `escalation timer` handling changed to *each msg.topic independently*.
**Verification:** T1 and T2 rerun and passed; regression (B, T3, T4, closed) and new edge case T5 (ack without device_id) passed. See `evidence/phase3/escalation-test-runs.txt` (RETEST section).


---

## DEF-004: Concurrent alarms on two doors produce only one escalation
**Severity:** Critical · **Priority:** P1 · **Status:** Fixed, verified
**Component:** Escalation

**Steps to reproduce**
1. Clear Mailpit.
2. `python device_sim.py door forced --id 1`
3. 2 s later: `python device_sim.py door forced --id 2`
4. Send no acks. Wait 35 s.

**Expected:** Two escalations (door 1 at ~30 s, door 2 at ~32 s).
**Actual:** Only door 1 escalates. Door 2's alarm is alerted but its escalation is lost.
**Likely cause:** Same shared timer as DEF-003; second message arrives while the timer is running and is ignored.
**Evidence:** `evidence/phase3/escalation-test-runs.txt` (T2)
**Fix:** Timer keyed per door: `key by door` sets `msg.topic = payload.device_id` on alarms; `cancel timer` sets the same key on acks; `escalation timer` handling changed to *each msg.topic independently*.
**Verification:** T1 and T2 rerun and passed; regression (B, T3, T4, closed) and new edge case T5 (ack without device_id) passed. See `evidence/phase3/escalation-test-runs.txt` (RETEST section).


---

## DEF-005: Alert subject does not identify the door
**Severity:** Minor · **Priority:** P3 · **Status:** Fixed, verified
**Component:** Notification (`subject`, `esc subject`)

**Steps:** Force doors 1 and 2; view Mailpit inbox list.
**Expected:** Subject names the device, e.g. `ALERT: door-2 forced`.
**Actual:** Every alert is `ALERT: door forced`; the device is only in the body.
**Impact:** Operators scanning an inbox or pager can't triage without opening each message.
**Fix:** `subject` and `esc subject` set `msg.topic` with JSONata: `"ALERT: " & payload.device_id & " forced"` (and the escalation equivalent).
**Verification:** Automated suite TC-07 asserts the subject contains the device: `ALERT: door-11 forced`. See `evidence/phase3/regression-final.txt`.

---

## DEF-006: Ack trusts payload device_id over topic; one mismatched ack suppresses the wrong door's escalation
**Severity:** Major · **Priority:** P2 · **Status:** Fixed, verified (found by design review as OBS-001, confirmed by test T6)
**Component:** Escalation (`ack in`, `cancel timer`)

**Steps to reproduce**
1. Clear Mailpit.
2. `python device_sim.py door forced --id 1` and `python device_sim.py door forced --id 2`
3. Within 30 s, publish to topic `site/ack/door/1` the payload `{"device_id":"door-2","acked_by":"guard-1"}`
4. Wait 35 s.

**Expected:** Topic and payload disagree, so the ack is rejected (logged as invalid) and both doors escalate. Alternatively, the topic is authoritative and door 1 is acknowledged.
**Actual:** Door 2's escalation is cancelled; door 1 escalates. The ack is applied to the door named in the payload, which is not the door it was sent for.
**Impact:** A buggy or spoofed client can silence a different door's alarm. Combined with ENV-003 (anonymous plaintext MQTT), an attacker on the LAN can suppress escalation for any door.
**Suggested fix:** Derive the door ID from the topic (`site/ack/door/<n>` → `door-<n>`) and reject acks whose payload `device_id` doesn't match; route rejects to `invalid event`.
**Evidence:** `evidence/phase3/escalation-test-runs.txt` (T6)
**Fix:** `cancel timer` replaced by function node `validate ack`: door ID derived from the topic; ack accepted only when payload `device_id` matches; mismatches and missing IDs go to `invalid event` with `msg.error`.
**Verification:** T6 rerun: both doors escalate. Ack regression (B, T1, T3, T5) passed. See RETEST after ack validation fix.

---

## Environment / release risks (not defects in the flow)
- **ENV-001:** `nodered/node-red:3.1.9` ships Node.js 16.20.2 (end of life). Latest `node-red-node-email` (5.2.5) refuses to install (`EBADENGINE`, needs Node >= 20).
- **ENV-002:** The compatible `node-red-node-email@2` pulls dependencies with 8 high-severity npm advisories.
- **ENV-003:** MQTT is plaintext with anonymous access; any LAN device can publish a fake alarm or a fake ack (see README F3). Combined with DEF-003, a spoofed ack could suppress escalation.
