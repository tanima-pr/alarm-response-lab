# Test environment

Last updated: 2026-12-07. Update this file whenever a version, IP or setting changes.

## Host
| Item | Value |
|---|---|
| Machine | MacBook Air, Apple M4 |
| OS | macOS 26.5.1 |
| Hypervisor | UTM 5.0.9 (QEMU backend, "Virtualize") |
| Host IP | 192.168.18.2 |
| Tools | Wireshark 5.0.0, MQTTX 1.13.3 |

## Lab VM (`alarm-lab`)
| Item | Value |
|---|---|
| OS | Ubuntu Server 26.04.1 LTS, arm64, kernel 7.0.0-48 |
| Resources | 4 GB RAM, 2 vCPU, 25 GB disk (LVM root extended to 22 GB) |
| Hostname | `alarmlab` |
| Network | Bridged to Wi-Fi (en0), DHCP, IP 192.168.18.30 |
| Access | SSH (password auth) |
| Container runtime | docker.io 29.1.3, docker-compose-v2 2.40.3 |
| Baseline | `alarm-lab-baseline` UTM clone, kept powered off (restore point). Status: TODO confirm |

## Services (`lab/docker-compose.yml`)
| Service | Image (pinned) | Port(s) | Role |
|---|---|---|---|
| broker | eclipse-mosquitto:2.0.18 | 1883/tcp | MQTT event bus (anonymous, no TLS) |
| workflow | nodered/node-red:3.1.9 | 1880/tcp | Integration / rules layer |
| mail | axllent/mailpit:v1.20.0 | 8025 (UI), 1025 (SMTP) | Captures outgoing alert email locally |

Docker publishes broker port 1883 to container IP 172.18.0.2 (bridge network `alarm-lab_default`).

## Known capture behaviour
- Wireshark on the Mac (en0 or bridge100) only sees VM-to-Mac packets; Mac-to-VM packets are not visible. Capture on the VM with `tcpdump` for both directions.
- `tcpdump -i any` on the VM records each packet twice (enp0s1 and the Docker bridge), so Wireshark flags duplicates as Retransmission / Dup ACK. Filter with `ip.addr == 192.168.18.30` to see one leg.
