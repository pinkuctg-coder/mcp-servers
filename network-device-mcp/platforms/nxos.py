"""NX-OS platform driver: Netmiko device_type + command semantics."""

import re


NETMIKO_DEVICE_TYPE = "cisco_nxos"

SHOW_VERSION = "show version"
SHOW_OSPF_NEIGHBORS = "show ip ospf neighbor"
SHOW_BGP_SUMMARY = "show ip bgp summary"


def config_section_command(section: str) -> str:
    return f"show running-config | section '{section}'"


def render_interface(interface: str, ip: str, mask: str, description: str = "") -> list[str]:
    cmds = [f"interface {interface}"]
    if interface.lower().startswith("eth"):
        cmds.append(" no switchport")          # NX-OS Ethernet ports default to L2
    if description:
        cmds.append(f" description {description}")
    cmds.append(f" ip address {ip} {mask}")
    cmds.append(" no shutdown")
    return cmds


def render_ospf(process_id: int, router_id: str, area: str, interfaces: list[str]) -> list[str]:
    """NX-OS: the feature must be enabled, and interfaces use 'ip router ospf'."""
    cmds = ["feature ospf", f"router ospf {process_id}", f"  router-id {router_id}"]
    for i in interfaces:
        cmds += [f"interface {i}", f"  ip router ospf {process_id} area {area}"]
    return cmds


def render_bgp(asn: int, router_id: str, neighbors: list[dict], networks: list[str]) -> list[str]:
    """NX-OS: 'feature bgp' first; router-id (not 'bgp router-id'); networks in
    CIDR (no 'mask'); each neighbor activated by an indented address-family
    (there is no 'exit-address-family' on NX-OS)."""
    cmds = ["feature bgp", f"router bgp {asn}", f"  router-id {router_id}",
            "  address-family ipv4 unicast"]
    for net in networks:
        cmds.append(f"    network {net}")          # NX-OS takes CIDR directly
    for n in neighbors:
        cmds += [f"  neighbor {n['ip']}", f"    remote-as {n['remote_as']}"]
        if n.get("update_source"):
            cmds.append(f"    update-source {n['update_source']}")
        if n.get("ebgp_multihop"):
            cmds.append(f"    ebgp-multihop {n['ebgp_multihop']}")
        cmds.append("    address-family ipv4 unicast")
    return cmds


def parse_ospf_neighbors(output: str) -> list[dict]:
    """Handles both broadcast (FULL/DR) and point-to-point (FULL/ -) states —
    the p2p state contains a space, so the state field is matched non-greedily."""
    out = []
    for line in output.splitlines():
        m = re.match(r"^\s*(\d+\.\d+\.\d+\.\d+)\s+(\d+)\s+(.+?)\s+(\S+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\S+)\s*$", line)
        if m:
            out.append({"neighbor_id": m.group(1), "state": m.group(3).strip(),
                        "address": m.group(5), "interface": m.group(6)})
    return out


def parse_bgp_summary(output: str) -> list[dict]:
    out = []
    for line in output.splitlines():
        m = re.match(r"^(\d+\.\d+\.\d+\.\d+)\s+\d+\s+(\d+)\s+.*\s(\S+)\s*$", line)
        if m:
            last = m.group(3)
            established = last.isdigit()
            out.append({"neighbor": m.group(1), "remote_as": int(m.group(2)),
                        "established": established,
                        "state": f"Established ({last} pfx)" if established else last})
    return out
