# CML lab context

## Live VMware devices (always-on, exam practice — treat with care)
- 192.168.89.71  cat8Kv71  ios-xe
- 192.168.89.72  cat8Kv72  ios-xe
- 192.168.89.73  nx9K73    nxos

## CML controller
https://192.168.89.100  (manage via the cml tools)

## CML lab TRIANGLE-v11 (disposable sandbox — preferred for experiments)
- r1   192.168.89.181  ios-xe
- r2   192.168.89.182  ios-xe
- sw3  192.168.89.183  nxos   (NX-OS: needs 'feature bgp'/'feature ospf' before those protocols)
Gateway: 192.168.89.101
Also add an unmanaged switch SW0 and an external_connector named ext.
Set ext's node config text to "bridge0" (external connectors default to virbr0, an
isolated NAT network — bridge0 is the real LAN).
Management links — use these EXACT interface names:
- r1  GigabitEthernet1 <-> SW0 port0
- r2  GigabitEthernet1 <-> SW0 port1
- sw3 mgmt0            <-> SW0 port2
- ext port              <-> SW0 port3      (the external connector's single interface is called "port", not "port0")

### TRIANGLE-v11 link addressing (/30 per link)
- r1 <-> r2 : 10.0.12.1  <-> 10.0.12.2
- r1 <-> sw3: 10.0.13.1  <-> 10.0.13.2
- r2 <-> sw3: 10.0.23.1  <-> 10.0.23.2
Loopback0 (router-id): r1 10.1.0.181, r2 10.1.0.182, sw3 10.1.0.183
A device NEVER lists its own address as a BGP neighbor.

# Hard rules
- NEVER modify Loopback0 on a RUNNING device (router-ID anchor). Day-0 Loopback0 is fine.
- Never save_config without explicit instruction.
- Never apply ACLs to mgmt interfaces (Gi1, mgmt0) or vty without explicit confirmation.
- Verify every config change with a check/show tool before claiming success.
- send_config must use the target platform's syntax; never push IOS-XE syntax to nxos or vice versa.
- When referring to a lab, always show its Title (name), not just the id. Resolve id->title via list_labs if needed.

