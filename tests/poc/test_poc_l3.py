# ruff: noqa: F811  (imported pytest fixtures are used as test arguments)
"""Track B (L3 unicast routing): Level 1 (control plane) tests for VRF and port RIF."""

import pytest
from saichallenger.common.sai_data import SaiObjType

from .lib import data
from .lib.l3 import (
    assert_oid_removed,
    neighbor_nexthop,  # noqa: F401  (pytest fixture)
    next_hop_group,  # noqa: F401  (pytest fixture)
    port_rif,  # noqa: F401  (pytest fixture)
    port_rif_ctx,
    route,  # noqa: F401  (pytest fixture)
    vlan_rif,  # noqa: F401  (pytest fixture)
    vlan_rif_ctx,
    vrf,  # noqa: F401  (pytest fixture)
)

pytestmark = pytest.mark.l3

D = data.load("l3")  # test-chosen values: tests/poc/data/l3.json
NEIGHBOR_IP = D.neighbor.ip
NEIGHBOR_MAC = D.neighbor.mac
NEIGHBOR_IP_2 = D.neighbor.ip_2
NEIGHBOR_MAC_2 = D.neighbor.mac_2
NEIGHBOR_IP_V6 = D.neighbor.ip_v6
ROUTE_V4 = D.route.v4
ROUTE_V6 = D.route.v6
ROUTE_V4_HOST = D.route.v4_host
ROUTE_V6_HOST = D.route.v6_host
ROUTE_V4_DEFAULT = D.route.v4_default
ROUTE_V6_DEFAULT = D.route.v6_default

# defined by the SAI spec, so they stay here
PACKET_ACTION = "SAI_ROUTE_ENTRY_ATTR_PACKET_ACTION"
FORWARD = "SAI_PACKET_ACTION_FORWARD"
DROP = "SAI_PACKET_ACTION_DROP"
TRAP = "SAI_PACKET_ACTION_TRAP"
NEXT_HOP_ID = "SAI_ROUTE_ENTRY_ATTR_NEXT_HOP_ID"
SUCCESS = "SAI_STATUS_SUCCESS"


# Attributes of a new virtual router that have a default in the SAI spec
# (saivirtualrouter.h, @default). SRC_MAC_ADDRESS defaults to the switch
# SRC_MAC_ADDRESS, so its expected value is read from the switch (None here).
VRF_DEFAULTS = [
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_ADMIN_V4_STATE", "true", id="admin_v4"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_ADMIN_V6_STATE", "true", id="admin_v6"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS", None, id="src_mac"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_VIOLATION_TTL1_PACKET_ACTION", "SAI_PACKET_ACTION_TRAP", id="ttl1_action"),
    pytest.param(
        "SAI_VIRTUAL_ROUTER_ATTR_VIOLATION_IP_OPTIONS_PACKET_ACTION", "SAI_PACKET_ACTION_TRAP", id="ip_options_action"
    ),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_UNKNOWN_L3_MULTICAST_PACKET_ACTION", "SAI_PACKET_ACTION_DROP", id="unknown_l3_mc_action"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_LABEL", "", id="label"),
]


@pytest.mark.parametrize("attr, expected", VRF_DEFAULTS)
def test_poc_l3_vrf_default_attrs(npu, vrf, attr, expected):
    """A new VRF reports the SAI default for the attribute under test.

    Creates a non-default VRF with no attributes, reads the attribute and compares it with its SAI default
    (saivirtualrouter.h). SRC_MAC_ADDRESS is compared with the switch SAI_SWITCH_ATTR_SRC_MAC_ADDRESS.
    """
    # A new (non-default) VRF created with no attributes reports the SAI default
    # of every attribute that has one. One item per attribute, so a target that
    # cannot read one of them is recorded in its profile under expected_gaps
    # for that item only, not here.
    assert vrf != npu.default_vrf_oid, "the vrf fixture must give a non-default VRF"

    if expected is None:
        expected = npu.get(npu.switch_oid, ["SAI_SWITCH_ATTR_SRC_MAC_ADDRESS"]).value()

    value = npu.get(vrf, [attr]).value()
    assert value.lower() == expected.lower(), f"{attr}: got {value!r}, SAI default is {expected!r}"


# A value for every CREATE_AND_SET virtual router attribute that differs from
# its SAI default (saivirtualrouter.h, @default), so reading it back proves the
# set or create took effect: it cannot come from the default. The third element
# is a placeholder of the attribute's type for the get.
VRF_NON_DEFAULTS = [
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_ADMIN_V4_STATE", "false", "true", id="admin_v4"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_ADMIN_V6_STATE", "false", "true", id="admin_v6"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS", D.vrf.src_mac, "00:00:00:00:00:00", id="src_mac"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_VIOLATION_TTL1_PACKET_ACTION", DROP, "", id="ttl1_action"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_VIOLATION_IP_OPTIONS_PACKET_ACTION", DROP, "", id="ip_options_action"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_UNKNOWN_L3_MULTICAST_PACKET_ACTION", TRAP, "", id="unknown_l3_mc_action"),
    pytest.param("SAI_VIRTUAL_ROUTER_ATTR_LABEL", D.vrf.label, "", id="label"),
]


def _assert_src_mac_not_switch_mac(npu, attr, value):
    # SRC_MAC_ADDRESS defaults to the switch SRC_MAC_ADDRESS. If the test value
    # were the same, reading it back would not prove anything.
    if attr == "SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS":
        switch_mac = npu.get(npu.switch_oid, ["SAI_SWITCH_ATTR_SRC_MAC_ADDRESS", "00:00:00:00:00:00"]).value()
        assert value.lower() != switch_mac.lower(), "test SRC_MAC must differ from the switch SRC_MAC (the default)"


@pytest.mark.parametrize("attr, value, placeholder", VRF_NON_DEFAULTS)
def test_poc_l3_vrf_set_readback(npu, vrf, attr, value, placeholder):
    """A VRF attribute set to a non-default value reads back as set.

    Creates a VRF with no attributes, sets the attribute under test to a non-default value, checks the set
    returns SAI_STATUS_SUCCESS and reads the attribute back. The VRF is removed on exit.
    """
    # The vrf fixture creates a VRF with no attributes. Set one attribute to a
    # non-default value and read it back. Same pattern as upstream
    # tests/ut/test_vrf_ut.py::test_set_attr.
    _assert_src_mac_not_switch_mac(npu, attr, value)

    status = npu.set(vrf, [attr, value], False)
    assert status == SUCCESS, f"set {attr}={value!r}: {status}"

    got = npu.get(vrf, [attr, placeholder]).value()
    assert got.lower() == value.lower(), f"{attr}: set {value!r}, read back {got!r}"


@pytest.mark.parametrize("attr, value, placeholder", VRF_NON_DEFAULTS)
def test_poc_l3_vrf_create_with_attrs(npu, attr, value, placeholder):
    """A VRF created with every CREATE_AND_SET attribute reads back the attribute under test as created.

    Creates a VRF with all VRF attributes at non-default values, checks the create returns SAI_STATUS_SUCCESS
    and reads the attribute under test back. The VRF is removed on exit.
    """
    # Create a VRF with every CREATE_AND_SET attribute at a non-default value
    # and read back the attribute under test. The vrf fixture always creates
    # with no attributes, so this test creates and removes its own VRF.
    _assert_src_mac_not_switch_mac(npu, attr, value)

    create_attrs = []
    for p in VRF_NON_DEFAULTS:
        create_attrs += [p.values[0], p.values[1]]

    # npu.create(..., False) returns (status, vid) on the redis and thrift clients
    status, vrf_oid = npu.create(SaiObjType.VIRTUAL_ROUTER, create_attrs, False)
    assert status == SUCCESS, f"VRF create with all attributes: {status}"
    try:
        got = npu.get(vrf_oid, [attr, placeholder]).value()
        assert got.lower() == value.lower(), f"{attr}: created with {value!r}, read back {got!r}"
    finally:
        npu.remove(vrf_oid)


def test_poc_l3_vrf_remove(npu):
    """A removed VRF is no longer reported by the switch.

    Creates a VRF with no attributes, checks its OID is listed, removes it and checks the OID is no longer listed.
    """
    # A removed VRF is no longer reported by the switch. Its own test, so a
    # target that cannot list objects is recorded for this check only.
    vrf_oid = npu.create(SaiObjType.VIRTUAL_ROUTER, [])
    removed = False

    def remove():
        nonlocal removed
        npu.remove(vrf_oid)
        removed = True

    try:
        assert_oid_removed(npu, SaiObjType.VIRTUAL_ROUTER, vrf_oid, remove)
    finally:
        if not removed:
            npu.remove(vrf_oid)


@pytest.mark.parametrize(
    "attr",
    [
        pytest.param("SAI_ROUTER_INTERFACE_ATTR_TYPE", id="type"),
        pytest.param("SAI_ROUTER_INTERFACE_ATTR_PORT_ID", id="port_id"),
        pytest.param("SAI_ROUTER_INTERFACE_ATTR_VIRTUAL_ROUTER_ID", id="vrf_id"),
    ],
)
def test_poc_l3_port_rif_create_attrs(npu, vrf, poc_ports, port_rif, attr):
    """A port RIF reads back the mandatory attribute under test as created.

    Creates a VRF and a port RIF on the first profile port (type PORT, that port, that VRF), then reads the
    attribute under test (TYPE, PORT_ID or VIRTUAL_ROUTER_ID) and compares it with the value used at create.
    """
    # The port_rif fixture creates the RIF with exactly these 3 attributes
    # (MANDATORY_ON_CREATE | CREATE_ONLY in sairouterinterface.h). Each reads
    # back as created.
    expected = {
        "SAI_ROUTER_INTERFACE_ATTR_TYPE": "SAI_ROUTER_INTERFACE_TYPE_PORT",
        "SAI_ROUTER_INTERFACE_ATTR_PORT_ID": npu.port_oids[poc_ports(1)[0]],
        "SAI_ROUTER_INTERFACE_ATTR_VIRTUAL_ROUTER_ID": vrf,
    }[attr]
    got = npu.get(port_rif, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: created with {expected!r}, read back {got!r}"


# Attributes of a port RIF that have a default in the SAI spec
# (sairouterinterface.h, @default). SRC_MAC_ADDRESS is checked in its own test
# because its default is the VRF's SRC_MAC_ADDRESS.
RIF_DEFAULTS = [
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_ADMIN_V4_STATE", "true", id="admin_v4"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_ADMIN_V6_STATE", "true", id="admin_v6"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_MTU", "1514", id="mtu"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_INGRESS_ACL", "oid:0x0", id="ingress_acl"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_EGRESS_ACL", "oid:0x0", id="egress_acl"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_NEIGHBOR_MISS_PACKET_ACTION", TRAP, id="neighbor_miss_action"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_V4_MCAST_ENABLE", "false", id="v4_mcast"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_V6_MCAST_ENABLE", "false", id="v6_mcast"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_LOOPBACK_PACKET_ACTION", FORWARD, id="loopback_action"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_IS_VIRTUAL", "false", id="is_virtual"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_NAT_ZONE_ID", "0", id="nat_zone_id"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_DISABLE_DECREMENT_TTL", "false", id="disable_decrement_ttl"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_ADMIN_MPLS_STATE", "false", id="admin_mpls"),
]


@pytest.mark.parametrize("attr, expected", RIF_DEFAULTS)
def test_poc_l3_port_rif_default_attrs(npu, port_rif, attr, expected):
    """A new port RIF reports the SAI default for the attribute under test.

    Creates a port RIF with only its mandatory attributes, reads the attribute and compares it with its SAI
    default (sairouterinterface.h).
    """
    # A port RIF created with only its mandatory attributes reports the SAI
    # default of every attribute that has one. One item per attribute, so a
    # target that cannot read one of them is recorded in its profile under
    # expected_gaps for that item only, not here.
    got = npu.get(port_rif, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


def test_poc_l3_port_rif_src_mac_default_from_vrf(npu, vrf, poc_ports):
    """A port RIF created without SRC_MAC_ADDRESS reports the SRC_MAC_ADDRESS of its VRF.

    Sets a test SRC_MAC_ADDRESS on the VRF, creates a port RIF on the first profile port without SRC_MAC_ADDRESS,
    reads SAI_ROUTER_INTERFACE_ATTR_SRC_MAC_ADDRESS and compares it with the VRF's.
    """
    # RIF SRC_MAC_ADDRESS: @default attrvalue SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS.
    # The VRF MAC is set explicitly first, so the expected value is known and
    # differs from the switch MAC (the VRF's own default). The RIF is created
    # without SRC_MAC and must report the VRF's MAC.
    vrf_mac = D.vrf.src_mac
    _assert_src_mac_not_switch_mac(npu, "SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS", vrf_mac)
    npu.set(vrf, ["SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS", vrf_mac])

    with port_rif_ctx(npu, vrf, poc_ports(1)[0]) as rif:
        got = npu.get(rif.oid, ["SAI_ROUTER_INTERFACE_ATTR_SRC_MAC_ADDRESS", "00:00:00:00:00:00"]).value()
    assert got.lower() == vrf_mac.lower(), f"RIF SRC_MAC: got {got!r}, VRF SRC_MAC is {vrf_mac!r}"


# A value for every CREATE_AND_SET port RIF attribute that differs from its SAI
# default (sairouterinterface.h, @default), so reading it back proves the set or
# create took effect. The third element is a placeholder of the attribute's type
# for the get. INGRESS_ACL and EGRESS_ACL are left out: a non-default value
# needs an ACL table.
RIF_NON_DEFAULTS = [
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_SRC_MAC_ADDRESS", D.port_rif.src_mac, "00:00:00:00:00:00", id="src_mac"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_ADMIN_V4_STATE", "false", "true", id="admin_v4"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_ADMIN_V6_STATE", "false", "true", id="admin_v6"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_MTU", D.port_rif.mtu, "0", id="mtu"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_NEIGHBOR_MISS_PACKET_ACTION", DROP, "", id="neighbor_miss_action"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_V4_MCAST_ENABLE", "true", "false", id="v4_mcast"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_V6_MCAST_ENABLE", "true", "false", id="v6_mcast"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_LOOPBACK_PACKET_ACTION", DROP, "", id="loopback_action"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_NAT_ZONE_ID", "1", "0", id="nat_zone_id"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_DISABLE_DECREMENT_TTL", "true", "false", id="disable_decrement_ttl"),
    pytest.param("SAI_ROUTER_INTERFACE_ATTR_ADMIN_MPLS_STATE", "true", "false", id="admin_mpls"),
]


def _assert_rif_src_mac_not_default(npu, attr, value):
    # RIF SRC_MAC defaults to the VRF SRC_MAC, which defaults to the switch MAC.
    # The test value must differ from both, or reading it back proves nothing.
    if attr == "SAI_ROUTER_INTERFACE_ATTR_SRC_MAC_ADDRESS":
        _assert_src_mac_not_switch_mac(npu, "SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS", value)
        assert value.lower() != D.vrf.src_mac.lower(), "test RIF SRC_MAC must differ from the test VRF SRC_MAC"


@pytest.mark.parametrize("attr, value, placeholder", RIF_NON_DEFAULTS)
def test_poc_l3_port_rif_set_readback(npu, port_rif, attr, value, placeholder):
    """A port RIF attribute set to a non-default value reads back as set.

    Creates a port RIF with only its mandatory attributes, sets the attribute under test to a non-default
    value, checks the set returns SAI_STATUS_SUCCESS and reads the attribute back.
    """
    # The port_rif fixture creates the RIF with only its mandatory attributes.
    # Set one attribute to a non-default value and read it back.
    _assert_rif_src_mac_not_default(npu, attr, value)

    status = npu.set(port_rif, [attr, value], False)
    assert status == SUCCESS, f"set {attr}={value!r}: {status}"

    got = npu.get(port_rif, [attr, placeholder]).value()
    assert got.lower() == value.lower(), f"{attr}: set {value!r}, read back {got!r}"


# IS_VIRTUAL is CREATE_ONLY with @default false. "false" is given at create only
# so the create covers every create-time attribute; its readback would not
# prove anything, so it is not an item of its own.
RIF_CREATE_ONLY = ["SAI_ROUTER_INTERFACE_ATTR_IS_VIRTUAL", "false"]


@pytest.mark.parametrize("attr, value, placeholder", RIF_NON_DEFAULTS)
def test_poc_l3_port_rif_create_with_attrs(npu, vrf, poc_ports, attr, value, placeholder):
    """A port RIF created with every CREATE_AND_SET attribute reads back the attribute under test as created.

    Creates a port RIF on the first profile port with all attributes at non-default values (IS_VIRTUAL false),
    then reads the attribute under test back and compares it with the value used at create.
    """
    # Create a port RIF with every CREATE_AND_SET attribute at a non-default
    # value and read back the attribute under test.
    _assert_rif_src_mac_not_default(npu, attr, value)

    create_attrs = list(RIF_CREATE_ONLY)
    for p in RIF_NON_DEFAULTS:
        create_attrs += [p.values[0], p.values[1]]

    with port_rif_ctx(npu, vrf, poc_ports(1)[0], create_attrs) as rif:
        got = npu.get(rif.oid, [attr, placeholder]).value()
    assert got.lower() == value.lower(), f"{attr}: created with {value!r}, read back {got!r}"


def test_poc_l3_port_rif_remove(npu, vrf, poc_ports):
    """A removed port RIF is no longer reported by the switch.

    Creates a port RIF on the first profile port, checks its OID is listed, removes it and checks the OID is
    no longer listed.
    """
    # A removed port RIF is no longer reported by the switch. Its own test, so
    # a target that cannot list objects is recorded for this check only.
    with port_rif_ctx(npu, vrf, poc_ports(1)[0]) as rif:
        assert_oid_removed(npu, SaiObjType.ROUTER_INTERFACE, rif.oid, rif.remove)


def test_poc_l3_port_rif_port_restored(npu, vrf, poc_ports):
    """After the port RIF is removed, the port_rif_ctx restore step puts the port back as it was before.

    SAI does not restore the port by itself; port_rif_ctx re-creates the bridge port and VLAN member on exit.
    Before, reads the port's PORT_VLAN_ID, its default-VLAN member's tagging mode and its bridge port's admin
    state. Makes the first profile port a routed port with port_rif_ctx and checks it left the default VLAN.
    After the context exits, reads back what the restore step created: a bridge port of type PORT for the port
    on the 802.1Q bridge, a default-VLAN member for it, and compares the three values with those read before.
    """
    # poc_ports(n) returns the first n profile port indices;
    # get_vlan_member() returns None if the bridge port is not a member.
    port_idx = poc_ports(1)[0]
    port_oid = npu.port_oids[port_idx]
    old_bp_oid = npu.dot1q_bp_oids[port_idx]

    # The values the restore step must put back. Positive control: the port
    # starts as a default-VLAN member.
    old_member_oid = npu.get_vlan_member(npu.default_vlan_oid, old_bp_oid)
    assert old_member_oid is not None, f"bridge port {old_bp_oid} is not a default-VLAN member before the test"
    before = {
        "PORT_VLAN_ID": npu.get(port_oid, ["SAI_PORT_ATTR_PORT_VLAN_ID"]).value(),
        "VLAN_TAGGING_MODE": npu.get(old_member_oid, ["SAI_VLAN_MEMBER_ATTR_VLAN_TAGGING_MODE"]).value(),
        "bridge port ADMIN_STATE": npu.get(old_bp_oid, ["SAI_BRIDGE_PORT_ATTR_ADMIN_STATE"]).value(),
    }

    with port_rif_ctx(npu, vrf, port_idx):
        # Positive control: the port really left the default VLAN
        assert npu.get_vlan_member(npu.default_vlan_oid, old_bp_oid) is None

    # The exit step creates a new bridge port and stores its OID in npu.dot1q_bp_oids
    bp_oid = npu.dot1q_bp_oids[port_idx]
    bridge_ports = npu.get(npu.dot1q_br_oid, ["SAI_BRIDGE_ATTR_PORT_LIST"]).to_list()
    assert bp_oid in bridge_ports
    assert npu.get(bp_oid, ["SAI_BRIDGE_PORT_ATTR_TYPE"]).value() == "SAI_BRIDGE_PORT_TYPE_PORT"
    assert npu.get(bp_oid, ["SAI_BRIDGE_PORT_ATTR_PORT_ID"]).oid() == port_oid

    vlan_member_oid = npu.get_vlan_member(npu.default_vlan_oid, bp_oid)
    assert vlan_member_oid is not None

    after = {
        "PORT_VLAN_ID": npu.get(port_oid, ["SAI_PORT_ATTR_PORT_VLAN_ID"]).value(),
        "VLAN_TAGGING_MODE": npu.get(vlan_member_oid, ["SAI_VLAN_MEMBER_ATTR_VLAN_TAGGING_MODE"]).value(),
        "bridge port ADMIN_STATE": npu.get(bp_oid, ["SAI_BRIDGE_PORT_ATTR_ADMIN_STATE"]).value(),
    }
    assert after == before, f"after the restore: {after}, before the port RIF: {before}"


# IP address families of the neighbor and next hop tests
IP_FAMILIES = [
    pytest.param(NEIGHBOR_IP, id="v4"),
    pytest.param(NEIGHBOR_IP_V6, id="v6"),
]

NEIGHBOR_DST_MAC = "SAI_NEIGHBOR_ENTRY_ATTR_DST_MAC_ADDRESS"
MAC_PLACEHOLDER = "00:00:00:00:00:00"


@pytest.mark.parametrize("ip", IP_FAMILIES)
def test_poc_l3_neighbor_create_attrs(npu, port_rif, neighbor_nexthop, ip):
    """A neighbor reads back DST_MAC_ADDRESS as created.

    Creates a neighbor (ip, NEIGHBOR_MAC) on a port RIF with only DST_MAC_ADDRESS (MANDATORY_ON_CREATE), reads
    it back and compares it with NEIGHBOR_MAC.
    """
    # port_rif is listed before neighbor_nexthop so the RIF is torn down last.
    # Keys are read with the two-element form, as in upstream test_route.py:
    # the second element is a placeholder of the attribute's type.
    # IP_ADDR_FAMILY (READ_ONLY) is not read: a get of it stops syncd on some
    # targets (see refined_tests.md test 5).
    key = neighbor_nexthop.create_neighbor(port_rif, ip, NEIGHBOR_MAC)
    got = npu.get(key, [NEIGHBOR_DST_MAC, MAC_PLACEHOLDER]).value()
    assert got.lower() == NEIGHBOR_MAC.lower(), f"{NEIGHBOR_DST_MAC}: created with {NEIGHBOR_MAC!r}, read back {got!r}"


# Neighbor attributes with a fixed default in the SAI spec (saineighbor.h,
# @default). ENCAP_INDEX (@default internal) has no fixed value and
# ENCAP_IMPOSE_INDEX is @deprecated, so both are left out. The third element is
# a placeholder of the attribute's type for the get.
NEIGHBOR_DEFAULTS = [
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_PACKET_ACTION", FORWARD, "", id="packet_action"),
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_USER_TRAP_ID", "oid:0x0", "oid:0x0", id="user_trap_id"),
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_NO_HOST_ROUTE", "false", "true", id="no_host_route"),
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_META_DATA", "0", "0", id="meta_data"),
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_COUNTER_ID", "oid:0x0", "oid:0x0", id="counter_id"),
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_IS_LOCAL", "true", "false", id="is_local"),
]


@pytest.mark.parametrize("ip", IP_FAMILIES)
@pytest.mark.parametrize("attr, expected, placeholder", NEIGHBOR_DEFAULTS)
def test_poc_l3_neighbor_default_attrs(npu, port_rif, neighbor_nexthop, attr, expected, placeholder, ip):
    """A new neighbor reports the SAI default for the attribute under test.

    Creates a neighbor on a port RIF with only DST_MAC_ADDRESS, reads the attribute and compares it with its SAI
    default (saineighbor.h).
    """
    # One item per attribute and family, so a target that cannot read one of
    # them is recorded in its profile under expected_gaps for that item only.
    key = neighbor_nexthop.create_neighbor(port_rif, ip, NEIGHBOR_MAC)
    got = npu.get(key, [attr, placeholder]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


# A value for CREATE_AND_SET neighbor attributes that differs from the value
# the neighbor has before (DST_MAC_ADDRESS: NEIGHBOR_MAC, which the tests create
# it with; the others: their saineighbor.h @default), so reading it back proves
# the set or create took effect. Left out: USER_TRAP_ID and COUNTER_ID (need a
# trap or counter object), META_DATA (valid range comes from
# SAI_SWITCH_ATTR_NEIGHBOR_DST_USER_META_DATA_RANGE), IS_LOCAL (false is for
# remote neighbors in VOQ systems), ENCAP_INDEX and ENCAP_IMPOSE_INDEX.
NEIGHBOR_NON_DEFAULTS = [
    pytest.param(NEIGHBOR_DST_MAC, NEIGHBOR_MAC_2, MAC_PLACEHOLDER, id="dst_mac"),
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_PACKET_ACTION", DROP, "", id="packet_action"),
    pytest.param("SAI_NEIGHBOR_ENTRY_ATTR_NO_HOST_ROUTE", "true", "false", id="no_host_route"),
]


@pytest.mark.parametrize("ip", IP_FAMILIES)
@pytest.mark.parametrize("attr, value, placeholder", NEIGHBOR_NON_DEFAULTS)
def test_poc_l3_neighbor_set_readback(npu, port_rif, neighbor_nexthop, attr, value, placeholder, ip):
    """A neighbor attribute set to a new value reads back as set.

    Creates a neighbor on a port RIF with only DST_MAC_ADDRESS (NEIGHBOR_MAC), sets the attribute under test to a
    value that differs from its current one, checks the set returns SAI_STATUS_SUCCESS and reads it back.
    """
    assert NEIGHBOR_MAC_2.lower() != NEIGHBOR_MAC.lower(), "the set DST_MAC must differ from the created one"
    key = neighbor_nexthop.create_neighbor(port_rif, ip, NEIGHBOR_MAC)

    status = npu.set(key, [attr, value], False)
    assert status == SUCCESS, f"set {attr}={value!r}: {status}"

    got = npu.get(key, [attr, placeholder]).value()
    assert got.lower() == value.lower(), f"{attr}: set {value!r}, read back {got!r}"


@pytest.mark.parametrize("ip", IP_FAMILIES)
@pytest.mark.parametrize("attr, value, placeholder", NEIGHBOR_NON_DEFAULTS)
def test_poc_l3_neighbor_create_with_attrs(npu, port_rif, neighbor_nexthop, attr, value, placeholder, ip):
    """A neighbor created with the attributes of NEIGHBOR_NON_DEFAULTS reads back the attribute under test.

    Creates a neighbor on a port RIF with DST_MAC_ADDRESS NEIGHBOR_MAC_2, PACKET_ACTION DROP and NO_HOST_ROUTE
    true, then reads the attribute under test back and compares it with the value used at create.
    """
    values = {p.values[0]: p.values[1] for p in NEIGHBOR_NON_DEFAULTS}
    mac = values.pop(NEIGHBOR_DST_MAC)
    extra = [item for pair in values.items() for item in pair]

    key = neighbor_nexthop.create_neighbor(port_rif, ip, mac, extra)
    got = npu.get(key, [attr, placeholder]).value()
    assert got.lower() == value.lower(), f"{attr}: created with {value!r}, read back {got!r}"


@pytest.mark.parametrize("ip", IP_FAMILIES)
def test_poc_l3_neighbor_remove(npu, port_rif, neighbor_nexthop, ip):
    """A removed neighbor can no longer be read.

    Creates a neighbor on a port RIF, checks a get of DST_MAC_ADDRESS returns SAI_STATUS_SUCCESS, removes the
    neighbor and checks the same get no longer returns SAI_STATUS_SUCCESS.
    """
    # A neighbor is a key object (no OID), so it is not listed by OID; a get on
    # its key is used instead. Positive control: the get works before the remove.
    key = neighbor_nexthop.create_neighbor(port_rif, ip, NEIGHBOR_MAC)
    status, _ = npu.get(key, [NEIGHBOR_DST_MAC, MAC_PLACEHOLDER], False)
    assert status == SUCCESS, f"get before remove: {status}"

    neighbor_nexthop.remove(key)

    status, _ = npu.get(key, [NEIGHBOR_DST_MAC, MAC_PLACEHOLDER], False)
    assert status != SUCCESS, "get of the removed neighbor still returns SAI_STATUS_SUCCESS"


@pytest.mark.parametrize("ip", IP_FAMILIES)
@pytest.mark.parametrize("attr", ["type", "ip", "rif_id"])
def test_poc_l3_nexthop_create_attrs(npu, port_rif, neighbor_nexthop, attr, ip):
    """An IP next hop reads back the mandatory attribute under test as created.

    Creates an IP next hop (TYPE IP, ip, the port RIF) with only its mandatory attributes and no neighbor, then
    reads TYPE, IP or ROUTER_INTERFACE_ID and compares it with the value used at create.
    """
    # TYPE, IP and ROUTER_INTERFACE_ID are MANDATORY_ON_CREATE | CREATE_ONLY for
    # TYPE_IP (sainexthop.h). The spec does not require a neighbor for the next
    # hop's IP, so none is created.
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, ip)
    name, expected = {
        "type": ("SAI_NEXT_HOP_ATTR_TYPE", "SAI_NEXT_HOP_TYPE_IP"),
        "ip": ("SAI_NEXT_HOP_ATTR_IP", ip),
        "rif_id": ("SAI_NEXT_HOP_ATTR_ROUTER_INTERFACE_ID", port_rif),
    }[attr]
    got = npu.get(nexthop_oid, [name]).value()
    assert got.lower() == expected.lower(), f"{name}: created with {expected!r}, read back {got!r}"


# Attributes of an IP next hop with a fixed default in the SAI spec
# (sainexthop.h, @default). The tunnel, SRv6 and MPLS attributes are left out:
# they are mandatory or @validonly for those next hop types, not TYPE_IP.
NEXTHOP_DEFAULTS = [
    pytest.param("SAI_NEXT_HOP_ATTR_COUNTER_ID", "oid:0x0", id="counter_id"),
    pytest.param("SAI_NEXT_HOP_ATTR_DISABLE_DECREMENT_TTL", "false", id="disable_decrement_ttl"),
]


@pytest.mark.parametrize("ip", IP_FAMILIES)
@pytest.mark.parametrize("attr, expected", NEXTHOP_DEFAULTS)
def test_poc_l3_nexthop_default_attrs(npu, port_rif, neighbor_nexthop, attr, expected, ip):
    """A new IP next hop reports the SAI default for the attribute under test.

    Creates an IP next hop with only its mandatory attributes, reads the attribute and compares it with its SAI
    default (sainexthop.h).
    """
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, ip)
    got = npu.get(nexthop_oid, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


@pytest.mark.parametrize("ip", IP_FAMILIES)
def test_poc_l3_nexthop_set_readback(npu, port_rif, neighbor_nexthop, ip):
    """DISABLE_DECREMENT_TTL set to true on an IP next hop reads back as true.

    Creates an IP next hop with only its mandatory attributes, sets DISABLE_DECREMENT_TTL to true (@default false),
    checks the set returns SAI_STATUS_SUCCESS and reads it back.
    """
    # The only CREATE_AND_SET attribute of an IP next hop that can be set
    # without another object (COUNTER_ID needs a counter).
    attr = "SAI_NEXT_HOP_ATTR_DISABLE_DECREMENT_TTL"
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, ip)

    status = npu.set(nexthop_oid, [attr, "true"], False)
    assert status == SUCCESS, f"set {attr}=true: {status}"

    got = npu.get(nexthop_oid, [attr, "false"]).value()
    assert got.lower() == "true", f"{attr}: set 'true', read back {got!r}"


@pytest.mark.parametrize("ip", IP_FAMILIES)
def test_poc_l3_nexthop_remove(npu, port_rif, neighbor_nexthop, ip):
    """A removed next hop is no longer reported by the switch.

    Creates an IP next hop on a port RIF, checks its OID is listed, removes it and checks the OID is no longer
    listed.
    """
    # Its own test, so a target that cannot list objects is recorded for this
    # check only.
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, ip)
    assert_oid_removed(npu, SaiObjType.NEXT_HOP, nexthop_oid, lambda: neighbor_nexthop.remove(nexthop_oid))


def _cpu_port_oid(npu):
    return npu.get(npu.switch_oid, ["SAI_SWITCH_ATTR_CPU_PORT", "oid:0x0"]).oid()


def _status(result):
    # npu.create(key, attrs, False) returns (status, vid) on both the redis
    # client (sai_redis_client.py) and the thrift client (sai_thrift_client.py).
    # A plain status string is also accepted for safety.
    return result[0] if isinstance(result, tuple) else result


# Prefixes of the route tests: subnet and host route, IPv4 and IPv6
ROUTE_PREFIXES = [
    pytest.param(ROUTE_V4, id="v4"),
    pytest.param(ROUTE_V6, id="v6"),
    pytest.param(ROUTE_V4_HOST, id="v4_host"),
    pytest.param(ROUTE_V6_HOST, id="v6_host"),
]


@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
@pytest.mark.parametrize("attr", ["next_hop_id", "packet_action"])
def test_poc_l3_route_create_attrs(npu, vrf, route, attr, prefix):
    """A route to the CPU port reads back NEXT_HOP_ID and PACKET_ACTION as created.

    Creates the route in a VRF with NEXT_HOP_ID the CPU port and PACKET_ACTION FORWARD, reads the attribute under
    test and compares it with the value used at create.
    """
    # Same call pattern as upstream test_dc_t1.py::test_basic_route: an IP2ME
    # route (next hop the CPU port, sairoute.h) with an explicit packet action.
    # Non-default packet actions are checked in test_poc_l3_route_create_with_attrs.
    cpu_port_oid = _cpu_port_oid(npu)
    key = route.create(vrf, prefix, [NEXT_HOP_ID, cpu_port_oid, PACKET_ACTION, FORWARD])
    name, expected, placeholder = {
        "next_hop_id": (NEXT_HOP_ID, cpu_port_oid, "oid:0x0"),
        "packet_action": (PACKET_ACTION, FORWARD, ""),
    }[attr]
    got = npu.get(key, [name, placeholder]).value()
    assert got.lower() == expected.lower(), f"{name}: created with {expected!r}, read back {got!r}"


# Route attributes with a fixed default in the SAI spec (sairoute.h,
# @default). NEXT_HOP_ID (@default SAI_NULL_OBJECT_ID) is left out: the route
# here is created with it, and a route without a next hop is a separate case.
# The third element is a placeholder of the attribute's type for the get.
ROUTE_DEFAULTS = [
    pytest.param(PACKET_ACTION, FORWARD, "", id="packet_action"),
    pytest.param("SAI_ROUTE_ENTRY_ATTR_USER_TRAP_ID", "oid:0x0", "oid:0x0", id="user_trap_id"),
    pytest.param("SAI_ROUTE_ENTRY_ATTR_META_DATA", "0", "0", id="meta_data"),
    pytest.param("SAI_ROUTE_ENTRY_ATTR_COUNTER_ID", "oid:0x0", "oid:0x0", id="counter_id"),
    pytest.param("SAI_ROUTE_ENTRY_ATTR_PREFIX_AGG_ID", "0", "0", id="prefix_agg_id"),
]


@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
@pytest.mark.parametrize("attr, expected, placeholder", ROUTE_DEFAULTS)
def test_poc_l3_route_default_attrs(npu, vrf, route, attr, expected, placeholder, prefix):
    """A new route reports the SAI default for the attribute under test.

    Creates the route in a VRF with only NEXT_HOP_ID (the CPU port), reads the attribute and compares it with its
    SAI default (sairoute.h).
    """
    # One item per attribute and prefix, so a target that cannot read one of
    # them is recorded in its profile under expected_gaps for that item only.
    # IP_ADDR_FAMILY (READ_ONLY) is not read: a get of the same attribute on a
    # neighbor stops syncd on some targets (see refined_tests.md test 5).
    key = route.create(vrf, prefix, [NEXT_HOP_ID, _cpu_port_oid(npu)])
    got = npu.get(key, [attr, placeholder]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
@pytest.mark.parametrize("action", [pytest.param(DROP, id="drop"), pytest.param(TRAP, id="trap")])
def test_poc_l3_route_create_with_attrs(npu, vrf, route, action, prefix):
    """A route created with a non-default PACKET_ACTION reads it back as created.

    Creates the route in a VRF with NEXT_HOP_ID the CPU port and PACKET_ACTION DROP or TRAP (@default FORWARD),
    then reads PACKET_ACTION back.
    """
    # The next hop is kept so only PACKET_ACTION differs from
    # test_poc_l3_route_create_attrs; sairoute.h says it is not effective for
    # DROP or TRAP, but it is still a valid attribute. Left out: META_DATA
    # (valid range comes from SAI_SWITCH_ATTR_ROUTE_DST_USER_META_DATA_RANGE),
    # USER_TRAP_ID and COUNTER_ID (need a trap or counter object), PREFIX_AGG_ID
    # (SRv6 VPN). Setting PACKET_ACTION and NEXT_HOP_ID on an existing route is
    # covered by test_poc_l3_route_set_readback and test_poc_l3_route_nexthop_set_readback.
    key = route.create(vrf, prefix, [NEXT_HOP_ID, _cpu_port_oid(npu), PACKET_ACTION, action])
    got = npu.get(key, [PACKET_ACTION, ""]).value()
    assert got == action, f"{PACKET_ACTION}: created with {action!r}, read back {got!r}"


@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
def test_poc_l3_route_remove(npu, vrf, route, prefix):
    """A removed route can no longer be read.

    Creates the route in a VRF with NEXT_HOP_ID the CPU port, checks a get of NEXT_HOP_ID returns
    SAI_STATUS_SUCCESS, removes the route and checks the same get no longer returns SAI_STATUS_SUCCESS.
    """
    # A route is a key object (no OID), so it is not listed by OID; a get on
    # its key is used instead. Positive control: the get works before the remove.
    # NEXT_HOP_ID is read because it is set at create; a get of a never-set
    # attribute fails on some targets (see test_poc_l3_route_default_attrs).
    key = route.create(vrf, prefix, [NEXT_HOP_ID, _cpu_port_oid(npu)])
    status, _ = npu.get(key, [NEXT_HOP_ID, "oid:0x0"], False)
    assert status == SUCCESS, f"get before remove: {status}"

    route.remove(key)

    status, _ = npu.get(key, [NEXT_HOP_ID, "oid:0x0"], False)
    assert status != SUCCESS, "get of the removed route still returns SAI_STATUS_SUCCESS"

# Next hop group types (sainexthopgroup.h, sai_next_hop_group_type_t).
NHG_UNORDERED = "SAI_NEXT_HOP_GROUP_TYPE_DYNAMIC_UNORDERED_ECMP"
NHG_ORDERED = "SAI_NEXT_HOP_GROUP_TYPE_DYNAMIC_ORDERED_ECMP"
NHG_TYPES = [
    pytest.param(NHG_UNORDERED, id="dynamic_unordered_ecmp"),
    pytest.param(NHG_ORDERED, id="dynamic_ordered_ecmp"),
    pytest.param("SAI_NEXT_HOP_GROUP_TYPE_FINE_GRAIN_ECMP", id="fine_grain_ecmp"),
    pytest.param("SAI_NEXT_HOP_GROUP_TYPE_PROTECTION", id="protection"),
    pytest.param("SAI_NEXT_HOP_GROUP_TYPE_CLASS_BASED", id="class_based"),
]
# The attribute, member and remove checks use only the two dynamic ECMP types.
# They share one attribute set (HIERARCHICAL_NEXTHOP, member WEIGHT); the other
# types have their own (CONFIGURED_SIZE and INDEX, SELECTION_MAP, member roles).
NHG_DYNAMIC = [(NHG_UNORDERED, "dynamic_unordered_ecmp"), (NHG_ORDERED, "dynamic_ordered_ecmp")]
NHG_DYNAMIC_TYPES = [pytest.param(t, id=tid) for t, tid in NHG_DYNAMIC]

NHG_TYPE = "SAI_NEXT_HOP_GROUP_ATTR_TYPE"
NHG_NEXT_HOP_COUNT = "SAI_NEXT_HOP_GROUP_ATTR_NEXT_HOP_COUNT"
NHG_MEMBER_LIST = "SAI_NEXT_HOP_GROUP_ATTR_NEXT_HOP_MEMBER_LIST"
MEMBER_GROUP_ID = "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_NEXT_HOP_GROUP_ID"
MEMBER_NEXT_HOP_ID = "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_NEXT_HOP_ID"
MEMBER_WEIGHT = "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_WEIGHT"
MEMBER_SEQUENCE_ID = "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_SEQUENCE_ID"


@pytest.mark.parametrize("group_type", NHG_TYPES)
def test_poc_l3_nhg_create_attrs(npu, next_hop_group, group_type):
    """A next hop group reads back the TYPE it was created with.

    Creates a next hop group with only TYPE (MANDATORY_ON_CREATE | CREATE_ONLY) set to the type under test and
    reads TYPE back.
    """
    # One item per group type, so a target that does not support a type is
    # recorded in its profile for that type only.
    group_oid = next_hop_group.create(group_type)
    got = npu.get(group_oid, [NHG_TYPE]).value()
    assert got == group_type, f"{NHG_TYPE}: created with {group_type!r}, read back {got!r}"


# Group attributes with a fixed default in sainexthopgroup.h (@default) that
# are valid for the dynamic ECMP types. Left out: SET_SWITCHOVER (@validonly
# PROTECTION), CONFIGURED_SIZE (@validonly FINE_GRAIN_ECMP or CLASS_BASED),
# SELECTION_MAP (@validonly CLASS_BASED).
NHG_DEFAULTS = [
    pytest.param(group_type, attr, expected, id=f"{aid}-{tid}")
    for group_type, tid in NHG_DYNAMIC
    for attr, expected, aid in (
        ("SAI_NEXT_HOP_GROUP_ATTR_COUNTER_ID", "oid:0x0", "counter_id"),
        ("SAI_NEXT_HOP_GROUP_ATTR_ARS_OBJECT_ID", "oid:0x0", "ars_object_id"),
        ("SAI_NEXT_HOP_GROUP_ATTR_HIERARCHICAL_NEXTHOP", "true", "hierarchical_nexthop"),
    )
]


@pytest.mark.parametrize("group_type, attr, expected", NHG_DEFAULTS)
def test_poc_l3_nhg_default_attrs(npu, next_hop_group, group_type, attr, expected):
    """A new next hop group reports the SAI default for the attribute under test.

    Creates a next hop group of the type under test with only TYPE, reads the attribute and compares it with its
    SAI default (sainexthopgroup.h).
    """
    group_oid = next_hop_group.create(group_type)
    got = npu.get(group_oid, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


@pytest.mark.parametrize("group_type", NHG_DYNAMIC_TYPES)
@pytest.mark.parametrize("attr", ["next_hop_count", "member_list"])
def test_poc_l3_nhg_members(npu, port_rif, neighbor_nexthop, next_hop_group, attr, group_type):
    """A next hop group reports its members as they are added and removed.

    Creates a group of the type under test and two IP next hops on a port RIF. Reads NEXT_HOP_COUNT or
    NEXT_HOP_MEMBER_LIST (both READ_ONLY) on the new group, after adding a member for each next hop, after
    removing the first member and after removing the second: 0, 1, 2, 1, 0 members.
    """
    # One item per attribute, so a target that cannot read one of them is
    # recorded in its profile for that attribute only. The first member is
    # removed first, so the list check shows the right member is left.
    nexthop_1 = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP)
    nexthop_2 = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP_2)
    group_oid = next_hop_group.create(group_type)

    def check(members, step):
        if attr == "next_hop_count":
            got = npu.get(group_oid, [NHG_NEXT_HOP_COUNT]).uint32()
            assert got == len(members), f"{step}: {NHG_NEXT_HOP_COUNT} is {got}, expected {len(members)}"
        else:
            got = npu.get(group_oid, [NHG_MEMBER_LIST]).to_list()
            assert sorted(got) == sorted(members), f"{step}: {NHG_MEMBER_LIST} is {got}, expected {members}"

    check([], "new group")
    member_1 = next_hop_group.add_member(group_oid, nexthop_1)
    check([member_1], "after adding member 1")
    member_2 = next_hop_group.add_member(group_oid, nexthop_2)
    check([member_1, member_2], "after adding member 2")
    next_hop_group.remove(member_1)
    check([member_2], "after removing member 1")
    next_hop_group.remove(member_2)
    check([], "after removing member 2")


@pytest.mark.parametrize("group_type", NHG_DYNAMIC_TYPES)
@pytest.mark.parametrize("attr", ["group_id", "next_hop_id"])
def test_poc_l3_nhg_member_create_attrs(npu, port_rif, neighbor_nexthop, next_hop_group, attr, group_type):
    """A next hop group member reads back the group and next hop it was created with.

    Creates an IP next hop on a port RIF, a group of the type under test and a member for the next hop, then
    reads NEXT_HOP_GROUP_ID or NEXT_HOP_ID (both MANDATORY_ON_CREATE) of the member.
    """
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP)
    group_oid = next_hop_group.create(group_type)
    member_oid = next_hop_group.add_member(group_oid, nexthop_oid)
    name, expected = {
        "group_id": (MEMBER_GROUP_ID, group_oid),
        "next_hop_id": (MEMBER_NEXT_HOP_ID, nexthop_oid),
    }[attr]
    got = npu.get(member_oid, [name]).value()
    assert got.lower() == expected.lower(), f"{name}: created with {expected!r}, read back {got!r}"


# Member attributes with a fixed default in sainexthopgroup.h (@default) that
# apply to members of the dynamic ECMP groups. SEQUENCE_ID applies only to
# DYNAMIC_ORDERED_ECMP. Left out: CONFIGURED_ROLE (PROTECTION only), INDEX
# (FINE_GRAIN_ECMP or CLASS_BASED only).
NHG_MEMBER_DEFAULTS = [
    pytest.param(group_type, attr, expected, id=f"{aid}-{tid}")
    for group_type, tid in NHG_DYNAMIC
    for attr, expected, aid in (
        (MEMBER_WEIGHT, "1", "weight"),
        ("SAI_NEXT_HOP_GROUP_MEMBER_ATTR_COUNTER_ID", "oid:0x0", "counter_id"),
        ("SAI_NEXT_HOP_GROUP_MEMBER_ATTR_MONITORED_OBJECT", "oid:0x0", "monitored_object"),
        ("SAI_NEXT_HOP_GROUP_MEMBER_ATTR_ARS_ALTERNATE_PATH", "false", "ars_alternate_path"),
    )
] + [pytest.param(NHG_ORDERED, MEMBER_SEQUENCE_ID, "0", id="sequence_id-dynamic_ordered_ecmp")]


@pytest.mark.parametrize("group_type, attr, expected", NHG_MEMBER_DEFAULTS)
def test_poc_l3_nhg_member_default_attrs(npu, port_rif, neighbor_nexthop, next_hop_group, group_type, attr, expected):
    """A new next hop group member reports the SAI default for the attribute under test.

    Creates an IP next hop on a port RIF, a group of the type under test and a member with only its mandatory
    attributes, reads the attribute and compares it with its SAI default (sainexthopgroup.h).
    """
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP)
    group_oid = next_hop_group.create(group_type)
    member_oid = next_hop_group.add_member(group_oid, nexthop_oid)
    got = npu.get(member_oid, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


# Non-default values (test-chosen, tests/poc/data/l3.json) for the
# CREATE_AND_SET member attributes that need no other object. Left out:
# COUNTER_ID and MONITORED_OBJECT (need a counter or a monitored object) and
# ARS_ALTERNATE_PATH (part of the ARS feature, not set up here).
NHG_MEMBER_NON_DEFAULTS = [
    pytest.param(group_type, MEMBER_WEIGHT, D.nhg.weight, id=f"weight-{tid}") for group_type, tid in NHG_DYNAMIC
] + [pytest.param(NHG_ORDERED, MEMBER_SEQUENCE_ID, D.nhg.sequence_id, id="sequence_id-dynamic_ordered_ecmp")]


@pytest.mark.parametrize(
    "group_type, attr, value",
    NHG_MEMBER_NON_DEFAULTS
    # NEXT_HOP_ID is set to a second next hop, created in the test (None here).
    + [pytest.param(group_type, MEMBER_NEXT_HOP_ID, None, id=f"next_hop_id-{tid}") for group_type, tid in NHG_DYNAMIC],
)
def test_poc_l3_nhg_member_set_readback(npu, port_rif, neighbor_nexthop, next_hop_group, group_type, attr, value):
    """A next hop group member reads back a set value for the attribute under test.

    Creates two IP next hops on a port RIF, a group of the type under test and a member for the first next hop.
    Sets the attribute to a value other than the one the member has (NEXT_HOP_ID: the second next hop), checks the
    set returns SAI_STATUS_SUCCESS and reads it back.
    """
    nexthop_1 = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP)
    nexthop_2 = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP_2)
    group_oid = next_hop_group.create(group_type)
    member_oid = next_hop_group.add_member(group_oid, nexthop_1)
    if value is None:
        value = nexthop_2

    status = npu.set(member_oid, [attr, value], False)
    assert status == SUCCESS, f"set {attr}={value}: {status}"

    got = npu.get(member_oid, [attr]).value()
    assert got.lower() == value.lower(), f"{attr}: set {value!r}, read back {got!r}"


@pytest.mark.parametrize("group_type, attr, value", NHG_MEMBER_NON_DEFAULTS)
def test_poc_l3_nhg_member_create_with_attrs(npu, port_rif, neighbor_nexthop, next_hop_group, group_type, attr, value):
    """A next hop group member created with a non-default attribute value reads it back.

    Creates an IP next hop on a port RIF, a group of the type under test and a member with the attribute set to a
    value other than its SAI default, then reads it back.
    """
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP)
    group_oid = next_hop_group.create(group_type)
    member_oid = next_hop_group.add_member(group_oid, nexthop_oid, [attr, value])
    got = npu.get(member_oid, [attr]).value()
    assert got.lower() == value.lower(), f"{attr}: created with {value!r}, read back {got!r}"


@pytest.mark.parametrize("group_type", NHG_DYNAMIC_TYPES)
def test_poc_l3_nhg_remove(npu, next_hop_group, group_type):
    """A removed next hop group is no longer reported by the switch.

    Creates a group of the type under test, checks its OID is listed, removes it and checks the OID is no longer
    listed.
    """
    # Its own test, so a target that cannot list objects is recorded for this
    # check only.
    group_oid = next_hop_group.create(group_type)
    assert_oid_removed(npu, SaiObjType.NEXT_HOP_GROUP, group_oid, lambda: next_hop_group.remove(group_oid))


@pytest.mark.parametrize("group_type", NHG_DYNAMIC_TYPES)
def test_poc_l3_nhg_member_remove(npu, port_rif, neighbor_nexthop, next_hop_group, group_type):
    """A removed next hop group member is no longer reported by the switch.

    Creates an IP next hop on a port RIF, a group of the type under test and a member, checks the member OID is
    listed, removes it and checks the OID is no longer listed.
    """
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, NEIGHBOR_IP)
    group_oid = next_hop_group.create(group_type)
    member_oid = next_hop_group.add_member(group_oid, nexthop_oid)
    assert_oid_removed(
        npu, SaiObjType.NEXT_HOP_GROUP_MEMBER, member_oid, lambda: next_hop_group.remove(member_oid)
    )


@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
@pytest.mark.parametrize("action", [pytest.param(DROP, id="drop"), pytest.param(TRAP, id="trap")])
def test_poc_l3_route_set_readback(npu, vrf, route, action, prefix):
    """A route PACKET_ACTION set to DROP or TRAP and back to FORWARD reads back each time.

    Creates the route in a VRF with NEXT_HOP_ID the CPU port and PACKET_ACTION FORWARD, sets the action under test
    and reads it back, then sets FORWARD and reads it back. Each set must return SAI_STATUS_SUCCESS.
    """
    # Model: upstream test_route_update (without traffic). The round trip back
    # to FORWARD checks the action can be restored, not only changed once.
    # Left out: META_DATA (valid range comes from
    # SAI_SWITCH_ATTR_ROUTE_DST_USER_META_DATA_RANGE), USER_TRAP_ID and
    # COUNTER_ID (need a trap or counter object). NEXT_HOP_ID set is covered by
    # test_poc_l3_route_nexthop_set_readback.
    key = route.create(vrf, prefix, [NEXT_HOP_ID, _cpu_port_oid(npu), PACKET_ACTION, FORWARD])

    for value in (action, FORWARD):
        status = npu.set(key, [PACKET_ACTION, value], False)
        assert status == SUCCESS, f"set {PACKET_ACTION}={value!r}: {status}"
        got = npu.get(key, [PACKET_ACTION, ""]).value()
        assert got == value, f"{PACKET_ACTION}: set {value!r}, read back {got!r}"


# Kinds of object SAI_ROUTE_ENTRY_ATTR_NEXT_HOP_ID may hold (sairoute.h,
# @objects NEXT_HOP, NEXT_HOP_GROUP, ROUTER_INTERFACE, PORT; the port is the
# CPU port for an IP2ME route). Cases: every change between two different
# kinds, a change to a second next hop, and a change to SAI_NULL_OBJECT_ID
# (@allownull true).
ROUTE_NEXTHOP_KINDS = ["nh", "nhg", "rif", "cpu"]
ROUTE_NEXTHOP_CHANGES = [
    pytest.param(old, new, id=f"{old}_to_{new}")
    for old in ROUTE_NEXTHOP_KINDS
    for new in ROUTE_NEXTHOP_KINDS
    if old != new
] + [
    pytest.param("nh", "nh2", id="nh_to_nh2"),
    pytest.param("nh", "null", id="nh_to_null"),
]
NULL_OID = "oid:0x0"


@pytest.mark.parametrize("old, new", ROUTE_NEXTHOP_CHANGES)
def test_poc_l3_route_nexthop_set_readback(npu, vrf, port_rif, neighbor_nexthop, next_hop_group, route, old, new):
    """A route NEXT_HOP_ID reads back as created, and as set when changed to another NEXT_HOP_ID value.

    Creates ROUTE_V4 in a VRF with PACKET_ACTION FORWARD and NEXT_HOP_ID one of: an IP next hop on a port RIF, a
    next hop group with that next hop as its one member, the port RIF, or the CPU port. Reads NEXT_HOP_ID back,
    sets it to another of these (or a second next hop, or SAI_NULL_OBJECT_ID), checks the set returns
    SAI_STATUS_SUCCESS and reads it back.
    """
    # Extends upstream test_route_update (next hop to next hop, without
    # packets: Level 1) to the other object types. The group has a member
    # because routing to an empty group is a DROP (sairoute.h). Next hops and
    # the group are created only when the case uses them (a group case also
    # creates its member's next hop); the port RIF fixture is always set up.
    # The fixtures remove them at teardown, the route first.
    oids = {}

    def oid(kind):
        if kind not in oids:
            if kind in ("nh", "nh2"):
                ip, mac = (NEIGHBOR_IP, NEIGHBOR_MAC) if kind == "nh" else (NEIGHBOR_IP_2, NEIGHBOR_MAC_2)
                neighbor_nexthop.create_neighbor(port_rif, ip, mac)
                oids[kind] = neighbor_nexthop.create_nexthop(port_rif, ip)
            elif kind == "nhg":
                oids[kind] = next_hop_group.create()
                next_hop_group.add_member(oids[kind], oid("nh"))
            elif kind == "rif":
                oids[kind] = port_rif
            elif kind == "cpu":
                oids[kind] = _cpu_port_oid(npu)
            elif kind == "null":
                oids[kind] = NULL_OID
            else:
                raise ValueError(f"unknown next hop kind {kind!r}")
        return oids[kind]

    key = route.create(vrf, ROUTE_V4, [NEXT_HOP_ID, oid(old), PACKET_ACTION, FORWARD])
    got = npu.get(key, [NEXT_HOP_ID, NULL_OID]).value()
    assert got.lower() == oid(old).lower(), f"{NEXT_HOP_ID}: created with {old} {oid(old)!r}, read back {got!r}"

    status = npu.set(key, [NEXT_HOP_ID, oid(new)], False)
    assert status == SUCCESS, f"set {NEXT_HOP_ID}={new} {oid(new)!r}: {status}"
    got = npu.get(key, [NEXT_HOP_ID, NULL_OID]).value()
    assert got.lower() == oid(new).lower(), f"{NEXT_HOP_ID}: set {new} {oid(new)!r}, read back {got!r}"


@pytest.mark.parametrize(
    "attr",
    [
        pytest.param("SAI_ROUTER_INTERFACE_ATTR_TYPE", id="type"),
        pytest.param("SAI_ROUTER_INTERFACE_ATTR_VLAN_ID", id="vlan_id"),
        pytest.param("SAI_ROUTER_INTERFACE_ATTR_VIRTUAL_ROUTER_ID", id="vrf_id"),
    ],
)
def test_poc_l3_vlan_rif_create_attrs(npu, vrf, vlan_rif, attr):
    """A VLAN RIF reads back the mandatory attribute under test as created.

    Creates a VRF, a VLAN and a VLAN RIF on it (type VLAN, that VLAN, that VRF), then reads the attribute under
    test (TYPE, VLAN_ID or VIRTUAL_ROUTER_ID) and compares it with the value used at create.
    """
    # The vlan_rif fixture creates the RIF with exactly these 3 attributes
    # (MANDATORY_ON_CREATE | CREATE_ONLY in sairouterinterface.h; VLAN_ID has
    # @condition TYPE == SAI_ROUTER_INTERFACE_TYPE_VLAN). No VLAN members are
    # created: Level 1 needs no forwarding.
    expected = {
        "SAI_ROUTER_INTERFACE_ATTR_TYPE": "SAI_ROUTER_INTERFACE_TYPE_VLAN",
        "SAI_ROUTER_INTERFACE_ATTR_VLAN_ID": vlan_rif.vlan,
        "SAI_ROUTER_INTERFACE_ATTR_VIRTUAL_ROUTER_ID": vrf,
    }[attr]
    got = npu.get(vlan_rif.oid, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: created with {expected!r}, read back {got!r}"


@pytest.mark.parametrize("attr, expected", RIF_DEFAULTS)
def test_poc_l3_vlan_rif_default_attrs(npu, vlan_rif, attr, expected):
    """A new VLAN RIF reports the SAI default for the attribute under test.

    Creates a VLAN RIF with only its mandatory attributes, reads the attribute and compares it with its SAI
    default (sairouterinterface.h).
    """
    # Same attribute list as the port RIF: the defaults do not depend on the
    # RIF type. One item per attribute, so a target that cannot read one of
    # them is recorded in its profile under expected_gaps for that item only.
    got = npu.get(vlan_rif.oid, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


def test_poc_l3_vlan_rif_src_mac_default_from_vrf(npu, vrf):
    """A VLAN RIF created without SRC_MAC_ADDRESS reports the SRC_MAC_ADDRESS of its VRF.

    Sets a test SRC_MAC_ADDRESS on the VRF, creates a VLAN RIF without SRC_MAC_ADDRESS, reads
    SAI_ROUTER_INTERFACE_ATTR_SRC_MAC_ADDRESS and compares it with the VRF's.
    """
    # RIF SRC_MAC_ADDRESS: @default attrvalue SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS.
    # The VRF MAC is set explicitly first, so the expected value is known and
    # differs from the switch MAC (the VRF's own default).
    vrf_mac = D.vrf.src_mac
    _assert_src_mac_not_switch_mac(npu, "SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS", vrf_mac)
    npu.set(vrf, ["SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS", vrf_mac])

    with vlan_rif_ctx(npu, vrf) as rif:
        got = npu.get(rif.oid, ["SAI_ROUTER_INTERFACE_ATTR_SRC_MAC_ADDRESS", "00:00:00:00:00:00"]).value()
    assert got.lower() == vrf_mac.lower(), f"RIF SRC_MAC: got {got!r}, VRF SRC_MAC is {vrf_mac!r}"


@pytest.mark.parametrize("attr, value, placeholder", RIF_NON_DEFAULTS)
def test_poc_l3_vlan_rif_set_readback(npu, vlan_rif, attr, value, placeholder):
    """A VLAN RIF attribute set to a non-default value reads back as set.

    Creates a VLAN RIF with only its mandatory attributes, sets the attribute under test to a non-default
    value, checks the set returns SAI_STATUS_SUCCESS and reads the attribute back.
    """
    _assert_rif_src_mac_not_default(npu, attr, value)

    status = npu.set(vlan_rif.oid, [attr, value], False)
    assert status == SUCCESS, f"set {attr}={value!r}: {status}"

    got = npu.get(vlan_rif.oid, [attr, placeholder]).value()
    assert got.lower() == value.lower(), f"{attr}: set {value!r}, read back {got!r}"


@pytest.mark.parametrize("attr, value, placeholder", RIF_NON_DEFAULTS)
def test_poc_l3_vlan_rif_create_with_attrs(npu, vrf, attr, value, placeholder):
    """A VLAN RIF created with non-default attributes reads back the attribute under test as created.

    Creates a VLAN RIF with every attribute in RIF_NON_DEFAULTS at its non-default value, plus IS_VIRTUAL false
    (INGRESS_ACL and EGRESS_ACL are left out: they need an ACL table), then reads the attribute under test back
    and compares it with the value used at create.
    """
    _assert_rif_src_mac_not_default(npu, attr, value)

    create_attrs = list(RIF_CREATE_ONLY)
    for p in RIF_NON_DEFAULTS:
        create_attrs += [p.values[0], p.values[1]]

    with vlan_rif_ctx(npu, vrf, create_attrs) as rif:
        got = npu.get(rif.oid, [attr, placeholder]).value()
    assert got.lower() == value.lower(), f"{attr}: created with {value!r}, read back {got!r}"


def test_poc_l3_vlan_rif_remove(npu, vrf):
    """A removed VLAN RIF is no longer reported by the switch.

    Creates a VLAN and a VLAN RIF on it, checks the RIF OID is listed, removes the RIF and checks the OID is no
    longer listed. The VLAN is removed on exit.
    """
    # Its own test, so a target that cannot list objects is recorded for this
    # check only.
    with vlan_rif_ctx(npu, vrf) as rif:
        assert_oid_removed(npu, SaiObjType.ROUTER_INTERFACE, rif.oid, rif.remove)


@pytest.mark.negative
@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
def test_poc_l3_route_duplicate_rejected(npu, vrf, route, prefix):
    """Creating an existing route again fails with SAI_STATUS_ITEM_ALREADY_EXISTS and leaves it unchanged.

    Creates the route in a VRF with NEXT_HOP_ID the CPU port and PACKET_ACTION FORWARD, creates it again with
    NEXT_HOP_ID null and PACKET_ACTION DROP, checks the status returned, then reads NEXT_HOP_ID and PACKET_ACTION
    back and compares them with the values of the first create.
    """
    # The duplicate uses different attributes so that the readback can tell a
    # reject from an overwrite; a null NEXT_HOP_ID (@allownull true) needs no
    # extra object. sairoute.h and saistatus.h do not state that a rejected
    # create leaves the entry unchanged; it follows from the create failing.
    # A target that deviates is recorded in its profile under expected_gaps.
    cpu_port_oid = _cpu_port_oid(npu)
    key = route.create(vrf, prefix, [NEXT_HOP_ID, cpu_port_oid, PACKET_ACTION, FORWARD])

    # Fresh attribute list: the client rewrites list items in place.
    result = npu.create(key, [NEXT_HOP_ID, "oid:0x0", PACKET_ACTION, DROP], False)
    assert _status(result) == "SAI_STATUS_ITEM_ALREADY_EXISTS"

    for name, expected, placeholder in (
        (NEXT_HOP_ID, cpu_port_oid, "oid:0x0"),
        (PACKET_ACTION, FORWARD, ""),
    ):
        got = npu.get(key, [name, placeholder]).value()
        assert got.lower() == expected.lower(), f"{name}: created with {expected!r}, read back {got!r} after the reject"


@pytest.mark.negative
@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
def test_poc_l3_route_invalid_nexthop_rejected(npu, vrf, prefix):
    """A route whose next hop is a VRF OID fails with SAI_STATUS_INVALID_ATTR_VALUE_0.

    Creates the route in a VRF with the VRF OID as NEXT_HOP_ID, a type the attribute does not accept, and checks
    the status returned. A route the target accepts is removed again.
    """
    # The VRF OID is a well-formed, existing OID of a type that NEXT_HOP_ID
    # does not accept (sairoute.h @objects: NEXT_HOP, NEXT_HOP_GROUP,
    # ROUTER_INTERFACE, PORT). saistatus.h (SAI_STATUS_INVALID_OBJECT_TYPE):
    # an OID passed as an attribute value uses SAI_STATUS_INVALID_ATTR_VALUE_0
    # plus the attribute's index in the list; NEXT_HOP_ID is at index 0.
    # A RIF OID is a valid next hop for a route; do not use one here.
    # A removed (stale) next hop OID is not used: a create that references a
    # removed OID stops syncd on some targets (see refined_tests.md test 2).
    # That the route is not created is checked in its own test,
    # test_poc_l3_route_invalid_nexthop_not_created, so a target recorded in
    # its profile for the status here still has that check.
    key = npu._route_entry_key(vrf, prefix)
    status = _status(npu.create(key, [NEXT_HOP_ID, vrf], False))
    # Nothing must be left behind. The status of this remove goes into the
    # message below, so a failed cleanup does not hide the wrong create status.
    cleanup = f"; remove of the created route: {npu.remove(key, False)}" if status == SUCCESS else ""
    assert status == "SAI_STATUS_INVALID_ATTR_VALUE_0", f"create returned {status}{cleanup}"


@pytest.mark.negative
@pytest.mark.parametrize("prefix", ROUTE_PREFIXES)
def test_poc_l3_route_invalid_nexthop_not_created(npu, vrf, route, prefix):
    """A rejected create of a route whose next hop is a VRF OID leaves no route behind.

    Creates the route in a VRF with the VRF OID as NEXT_HOP_ID and checks the create does not return
    SAI_STATUS_SUCCESS. Then checks a get of NEXT_HOP_ID on the route key does not return SAI_STATUS_SUCCESS,
    creates the route with the CPU port as next hop and checks the same get returns SAI_STATUS_SUCCESS.
    """
    # The exact status is checked in test_poc_l3_route_invalid_nexthop_rejected.
    key = npu._route_entry_key(vrf, prefix)
    status = _status(npu.create(key, [NEXT_HOP_ID, vrf], False))
    # Nothing must be left behind. The status of this remove goes into the
    # message below, so a failed cleanup does not hide the wrong create status.
    cleanup = f"; remove of the created route: {npu.remove(key, False)}" if status == SUCCESS else ""
    assert status != SUCCESS, f"create with a VRF OID as NEXT_HOP_ID returns SAI_STATUS_SUCCESS{cleanup}"

    # A route is a key object, so a get on its key checks it does not exist.
    # NEXT_HOP_ID is read because the positive control below sets it; a get of
    # a never-set attribute fails on some targets (see test_poc_l3_route_remove).
    status, _ = npu.get(key, [NEXT_HOP_ID, "oid:0x0"], False)
    assert status != SUCCESS, "get on the rejected route returns SAI_STATUS_SUCCESS"

    # Positive control: on a route that exists, the same get succeeds.
    route.create(vrf, prefix, [NEXT_HOP_ID, _cpu_port_oid(npu)])
    status, _ = npu.get(key, [NEXT_HOP_ID, "oid:0x0"], False)
    assert status == SUCCESS, f"get on the created route: {status}"


# Next hop IP and the route prefix that uses it, per IP address family
NEXTHOP_IN_USE_FAMILIES = [
    pytest.param(NEIGHBOR_IP, ROUTE_V4, id="v4"),
    pytest.param(NEIGHBOR_IP_V6, ROUTE_V6, id="v6"),
]


@pytest.mark.negative
@pytest.mark.parametrize("ip, prefix", NEXTHOP_IN_USE_FAMILIES)
def test_poc_l3_nexthop_in_use_rejected(npu, vrf, port_rif, route, neighbor_nexthop, ip, prefix):
    """Removing a next hop that a route uses fails with SAI_STATUS_OBJECT_IN_USE and leaves both unchanged.

    Creates an IP next hop on the port RIF and a route in a VRF with the next hop as NEXT_HOP_ID, tries to
    remove the next hop and checks the status. Then reads the next hop's TYPE, IP and ROUTER_INTERFACE_ID and
    the route's NEXT_HOP_ID and compares them with the values used at create.
    """
    # sainexthop.h (remove_next_hop) names no status for this case; saistatus.h
    # SAI_STATUS_OBJECT_IN_USE ("SAI Object is in use") is the only status with
    # this meaning. Neither header states that a rejected remove leaves the
    # objects unchanged; it follows from the remove failing. That the remove
    # succeeds once the route is gone is checked in its own test,
    # test_poc_l3_nexthop_remove_after_route_removed.
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, ip)
    key = route.create(vrf, prefix, [NEXT_HOP_ID, nexthop_oid])

    status = neighbor_nexthop.remove(nexthop_oid, do_assert=False)
    assert status == "SAI_STATUS_OBJECT_IN_USE"

    for name, expected in (
        ("SAI_NEXT_HOP_ATTR_TYPE", "SAI_NEXT_HOP_TYPE_IP"),
        ("SAI_NEXT_HOP_ATTR_IP", ip),
        ("SAI_NEXT_HOP_ATTR_ROUTER_INTERFACE_ID", port_rif),
    ):
        got = npu.get(nexthop_oid, [name]).value()
        assert got.lower() == expected.lower(), f"{name}: created with {expected!r}, read back {got!r} after the reject"

    got = npu.get(key, [NEXT_HOP_ID, NULL_OID]).value()
    assert got.lower() == nexthop_oid.lower(), (
        f"{NEXT_HOP_ID}: created with {nexthop_oid!r}, read back {got!r} after the reject"
    )


@pytest.mark.parametrize("ip, prefix", NEXTHOP_IN_USE_FAMILIES)
def test_poc_l3_nexthop_remove_after_route_removed(npu, vrf, port_rif, route, neighbor_nexthop, ip, prefix):
    """A next hop whose remove was rejected while a route used it can be removed once the route is gone.

    Creates an IP next hop on the port RIF and a route in a VRF with the next hop as NEXT_HOP_ID, tries to
    remove the next hop and checks the remove does not return SAI_STATUS_SUCCESS. Then removes the route and
    checks the next hop remove returns SAI_STATUS_SUCCESS.
    """
    # Positive control for test_poc_l3_nexthop_in_use_rejected: the reject
    # there is caused by the route, not by the next hop itself. The exact
    # status of the reject is checked there.
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, ip)
    key = route.create(vrf, prefix, [NEXT_HOP_ID, nexthop_oid])

    status = neighbor_nexthop.remove(nexthop_oid, do_assert=False)
    assert status != SUCCESS, "remove of a next hop a route uses returns SAI_STATUS_SUCCESS"

    status = route.remove(key, do_assert=False)
    assert status == SUCCESS, f"route remove: {status}"
    status = neighbor_nexthop.remove(nexthop_oid, do_assert=False)
    assert status == SUCCESS, f"next hop remove after the route remove: {status}"


# Default routes, one per IP address family, with the gateway (next hop) IP
# of the same family.
DEFAULT_ROUTES = [
    pytest.param(NEIGHBOR_IP_V6, ROUTE_V6_DEFAULT, id="v6"),
    pytest.param(NEIGHBOR_IP, ROUTE_V4_DEFAULT, id="v4"),
]


@pytest.mark.parametrize("gateway_ip, prefix", DEFAULT_ROUTES)
def test_poc_l3_route_default_create_remove(npu, vrf, port_rif, route, neighbor_nexthop, gateway_ip, prefix):
    """A default route (0.0.0.0/0 or ::/0) via a gateway next hop reads back its attributes and can be removed.

    Creates an IP next hop (the gateway) on the port RIF and the default route in a VRF with the next hop as
    NEXT_HOP_ID and PACKET_ACTION FORWARD, reads PACKET_ACTION and NEXT_HOP_ID, removes the route, checks the
    remove returns SAI_STATUS_SUCCESS and that a get of NEXT_HOP_ID no longer returns SAI_STATUS_SUCCESS.
    """
    # The headers (sairoute.h, saivirtualrouter.h, saiswitch.h) state no special
    # rule for default routes, so the checks are those of any route. The next
    # hop is an IP next hop (a gateway), the usual configuration of a default
    # route.
    nexthop_oid = neighbor_nexthop.create_nexthop(port_rif, gateway_ip)
    key = route.create(vrf, prefix, [NEXT_HOP_ID, nexthop_oid, PACKET_ACTION, FORWARD])

    got = npu.get(key, [PACKET_ACTION, ""]).value()
    assert got == FORWARD, f"{PACKET_ACTION}: created with {FORWARD!r}, read back {got!r}"
    got = npu.get(key, [NEXT_HOP_ID, NULL_OID]).value()
    assert got.lower() == nexthop_oid.lower(), f"{NEXT_HOP_ID}: created with {nexthop_oid!r}, read back {got!r}"

    status = route.remove(key, do_assert=False)
    assert status == SUCCESS, f"route {prefix} remove: {status}"

    status, _ = npu.get(key, [NEXT_HOP_ID, NULL_OID], False)
    assert status != SUCCESS, "get of the removed route still returns SAI_STATUS_SUCCESS"
