# Alarm Response Integration Lab

A hands-on QA lab that tests an event-driven physical-security alarm workflow: a door contact or panic button raises an event over MQTT, an integration layer validates it and applies rules, an alert goes to the security desk, and the alarm escalates to a supervisor if no responder acknowledges it within 30 seconds.

> Status: Phase 1 (test environment) and Phase 3 (workflow rules + testing) complete. 6 defects found, all fixed and verified; automated regression suite 11/11 on the final build. Field devices are **simulated** (`simulator/device_sim.py`); no physical hardware yet.

## Architecture
```
Simulated devices (door contact, panic button, responder ack)   simulator/device_sim.py
        │ MQTT over Wi-Fi
        ▼
Mosquitto broker ──► Node-RED rules ──► alert email: security desk     (Mailpit)
                       │  validate        │
                       │  per-door timer  └─ no ack in 30 s ─► escalation email: supervisor
                       └─ malformed / rejected ─► invalid-event handler
        (all in Docker on an Ubuntu 26.04 VM, UTM on macOS)
```
Full versions and IPs: [ENVIRONMENT.md](ENVIRONMENT.md).

## Scope and honesty notes
- **Devices are simulated.** Door contacts, panic buttons and responder acks come from `simulator/device_sim.py`, which publishes the same MQTT messages a real device would. Every simulated event carries `"simulated": true`. No physical hardware is in the loop yet; an ESP32 can replace the simulator without changing the workflow.
- **The workflow layer is Node-RED**, standing in for a commercial integration platform. The scenarios (forced door, alert, escalation if unacknowledged) are modelled on publicly described physical-security workflows; this lab is not affiliated with any vendor.
- **Built with AI assistance (Claude)** for setup guidance, the simulator, and the regression script. Test design decisions, test execution, defect triage and verification were done and checked by me against the evidence in `evidence/`.
- All timings were measured on a single laptop lab (Apple M4, Wi-Fi) and are not performance claims.

## Phase 1 findings (test environment)
| # | Observation | Evidence |
|---|---|---|
| F1 | Full MQTT lifecycle captured: Connect → ConnAck → Subscribe → SubAck → Publish (in) → Publish (out) | `evidence/phase1/02-mqtt-full.pcap`, `02-mqtt-full-handshake.png` |
| F2 | Broker forwarded a door event in **0.54 ms** on the wire; MQTTX reported ~15 ms end to end, so most latency is client/Wi-Fi, not the broker | same capture, frames 52 → 57 |
| F3 | **Security:** MQTT runs in plaintext with anonymous access. Topic and payload `{"state":"forced"}` are readable on the network, and anyone on the LAN could publish a fake alarm | hex pane of Publish frame |
| F4 | Events are QoS 0 (at most once): the broker never confirms delivery of an alarm | MQTT header flags `0x30` |
| F5 | Keep-alive pings every 60.00 s confirmed on the wire | `01-mqtt-roundtrip-en0.pcapng` |

## Phase 3: workflow rules and testing
Rules built in Node-RED (`lab/flows.json`):
1. **Validate** every door event (`forced` / `open` / `closed`); route malformed or unknown events to an invalid-event handler.
2. **Alert:** `forced` → email to `security-desk@lab.local`.
3. **Escalate:** if no valid acknowledgement on `site/ack/door/<n>` within 30 s → email to `supervisor@lab.local`. Timers are per door; an ack is accepted only if its payload `device_id` matches the door in its topic.

| ID | Test | Result |
|---|---|---|
| TC-01 | Valid forced event ingested | Pass |
| TC-02 to 05 | Malformed / unknown / missing state | Failed, fixed (DEF-001, DEF-002), retested: Pass |
| TC-06 | Regression after validation fix | Pass |
| TC-07 | Forced → security desk email (+78 ms) | Pass |
| TC-08 | Closed → no email | Pass |
| TC-09 | No ack → supervisor escalation (+30.1 s) | Pass |
| TC-10 | Ack within window → no escalation | Pass |
| TC-11 | Ack for wrong door | Failed (DEF-003, critical), fixed, retested: **Pass** |
| TC-12 | Two doors forced, no ack | Failed (DEF-004, critical), fixed, retested: **Pass** |
| TC-13 | Re-forced after ack escalates again | Pass |
| TC-14 | Stray ack before alarm doesn't pre-cancel | Pass |
| TC-15 | Ack missing device_id is ignored (fail-safe) | Pass |
| TC-16 | Ack topic says door 1, payload says door-2 | Failed (DEF-006, major), fixed, retested: **Pass** |

After the per-door fix, the full escalation suite was rerun as regression: all pass. All six defects (DEF-001 to DEF-006) fixed and verified.

### Automated regression suite
`tests/regression.py` runs every scenario in parallel (one door number per test, so they can't interfere), then asserts on the emails in Mailpit. ~50 s per run.
```bash
cd tests && ../simulator/.venv/bin/python regression.py
```
- Final build: **11/11 pass** (`evidence/phase3/regression-final.txt`)
- Same suite against the pre-fix build: **4/11**, failing exactly on the known defects (`evidence/phase3/regression-against-buggy-build.txt`). This proves the suite can catch the bugs, not just pass.
- Lesson from building it: the first version matched emails by subject, so against the old build every check failed for the wrong reason (old subjects didn't name the door). It now matches on the body and checks the subject separately.

Full defect write-ups: [defects/DEFECTS.md](defects/DEFECTS.md). Raw runs: `evidence/phase3/escalation-test-runs.txt`.

## Lessons from capturing
- Capture filters (BPF: `tcp port 1883`) and display filters (`mqtt`) are different languages.
- Capturing on the Mac showed only one direction; capturing on the VM with `tcpdump` showed both.
- "Retransmission" and "Dup ACK" flags in the VM capture are an artefact of seeing each packet on two interfaces, not real network faults.

## Repo layout
```
lab/            docker-compose.yml, broker config, Node-RED flows.json (current); history/ holds the flow before each fix
simulator/      device_sim.py (simulated door, panic and ack devices)
tests/          regression.py (automated suite)
defects/        DEFECTS.md (Jira-ready write-ups)
evidence/       packet captures and screenshots, per phase
ENVIRONMENT.md  versions, IPs, known behaviour
```

## How to run
On the lab VM:
```bash
cd ~/alarm-lab && docker compose up -d && docker compose ps
```
