# Lab spec: cml-mcp-test

## Topology (CML)
Create a lab named "cml-mcp-test" with three nodes:
- r1  = cat8000v  (ios-xe)
- r2  = cat8000v  (ios-xe)
- sw3 = nxosv9000 (nxos)
Links (use full interface names):
- r1 GigabitEthernet2 <-> sw3 Ethernet1/1
- r2 GigabitEthernet2 <-> sw3 Ethernet1/2
- r1 GigabitEthernet3 <-> r2 GigabitEthernet3
Also add an unmanaged switch SW0 and an external_connector ext (config "bridge0"),
and link r1 Gi1, r2 Gi1, sw3 mgmt0 each to SW0, and ext to SW0.
In every tool call, refer to this lab by its TITLE ("cml-mcp-test"), never by its UUID.

## Day-0 (management + loopback0)
Gateway 192.168.89.101 for all. mask /24.
- r1  hostname r1  mgmt 192.168.89.191/24  loopback0 10.1.0.191
- r2  hostname r2  mgmt 192.168.89.192/24  loopback0 10.1.0.192
- sw3 hostname sw3 mgmt 192.168.89.193/24  loopback0 10.1.0.193

## Day-1 (link IPs, /30 each)
- r1 Gi2  10.0.13.1/30   <->  sw3 Eth1/1 10.0.13.2/30
- r2 Gi2  10.0.23.1/30   <->  sw3 Eth1/2 10.0.23.2/30
- r1 Gi3  10.0.12.1/30   <->  r2 Gi3    10.0.12.2/30

## Day-2 (routing)

### OSPF (the underlay — MUST be configured and FULL before BGP)
OSPF process 1, area 0, on all three link interfaces AND loopback0 of every device.
Router-ids: r1 10.1.0.191, r2 10.1.0.192, sw3 10.1.0.193.
OSPF provides reachability between the loopbacks, which the loopback-peered
eBGP sessions below depend on.

### eBGP full triangle — peer over LOOPBACK0 addresses (not link addresses)
Because peers are loopbacks (reached via OSPF, multiple hops away), EVERY BGP
neighbor on BOTH ends MUST include:
  - update-source Loopback0
  - ebgp-multihop 2
Peer to the remote device's loopback0:
- r1  AS 65001, router-id 10.1.0.191:
    neighbor 10.1.0.193 remote-as 65003, update-source Loopback0, ebgp-multihop 2
    neighbor 10.1.0.192 remote-as 65002, update-source Loopback0, ebgp-multihop 2
- r2  AS 65002, router-id 10.1.0.192:
    neighbor 10.1.0.193 remote-as 65003, update-source Loopback0, ebgp-multihop 2
    neighbor 10.1.0.191 remote-as 65001, update-source Loopback0, ebgp-multihop 2
- sw3 AS 65003, router-id 10.1.0.193:
    neighbor 10.1.0.191 remote-as 65001, update-source Loopback0, ebgp-multihop 2
    neighbor 10.1.0.192 remote-as 65002, update-source Loopback0, ebgp-multihop 2
Each device advertises its own loopback0 /32.

Use the configure_bgp tool; pass update_source "Loopback0" and ebgp_multihop 2
on every neighbor. A device NEVER lists its own address as a neighbor.

## Expected result
6 OSPF adjacencies FULL first, then each device with 2 BGP sessions Established
(peering loopback-to-loopback).
