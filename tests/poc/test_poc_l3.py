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
    vlan_rif,  # noqa: F401  (pytest fixture)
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
    # A port RIF created with only its mandatory attributes reports the SAI
    # default of every attribute that has one. One item per attribute, so a
    # target that cannot read one of them is recorded in its profile under
    # expected_gaps for that item only, not here.
    got = npu.get(port_rif, [attr]).value()
    assert got.lower() == expected.lower(), f"{attr}: got {got!r}, SAI default is {expected!r}"


def test_poc_l3_port_rif_src_mac_default_from_vrf(npu, vrf, poc_ports):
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
    # A removed port RIF is no longer reported by the switch. Its own test, so
    # a target that cannot list objects is recorded for this check only.
    with port_rif_ctx(npu, vrf, poc_ports(1)[0]) as rif:
        assert_oid_removed(npu, SaiObjType.ROUTER_INTERFACE, rif.oid, rif.remove)


def test_poc_l3_port_rif_port_restored(npu, poc_ports):
    # Must run right after the RIF test (pytest keeps file order): its fixture
    # is already torn down, so the port should be back in the default VLAN.
    # poc_ports(n) returns the first n profile port indices;
    # get_vlan_member() returns None if the bridge port is not a member.
    port_idx = poc_ports(1)[0]
    bp_oid = npu.dot1q_bp_oids[port_idx]
    assert npu.get_vlan_member(npu.default_vlan_oid, bp_oid) is not None


def test_poc_l3_neighbor_nexthop_create_remove(npu, port_rif, neighbor_nexthop):
    # port_rif is listed before neighbor_nexthop so the RIF is torn down last.
    neighbor_key, nexthop_oid = neighbor_nexthop.create(port_rif, NEIGHBOR_IP, NEIGHBOR_MAC)

    # Keys are read with the two-element form, as in upstream test_route.py.
    # The second element is a placeholder of the attribute's type (a MAC here).
    mac = npu.get(neighbor_key, ["SAI_NEIGHBOR_ENTRY_ATTR_DST_MAC_ADDRESS", "00:00:00:00:00:00"]).value()
    assert mac.lower() == NEIGHBOR_MAC

    assert npu.get(nexthop_oid, ["SAI_NEXT_HOP_ATTR_TYPE"]).value() == "SAI_NEXT_HOP_TYPE_IP"
    assert npu.get(nexthop_oid, ["SAI_NEXT_HOP_ATTR_ROUTER_INTERFACE_ID"]).oid() == port_rif

    # The next hop uses the neighbor, so it is removed first
    neighbor_nexthop.remove(nexthop_oid)
    neighbor_nexthop.remove(neighbor_key)


def _cpu_port_oid(npu):
    return npu.get(npu.switch_oid, ["SAI_SWITCH_ATTR_CPU_PORT", "oid:0x0"]).oid()


def _status(result):
    # npu.create(key, attrs, False) returns (status, vid) on both the redis
    # client (sai_redis_client.py) and the thrift client (sai_thrift_client.py).
    # A plain status string is also accepted for safety.
    return result[0] if isinstance(result, tuple) else result


def _route_create_remove(npu, vrf, prefix):
    # Same call pattern as upstream test_dc_t1.py::test_basic_route: a route whose
    # next hop is the CPU port, with an explicit packet action.
    cpu_port_oid = _cpu_port_oid(npu)
    npu.create_route(prefix, vrf, cpu_port_oid, [PACKET_ACTION, FORWARD])
    try:
        route_key = npu._route_entry_key(vrf, prefix)
        action = npu.get(route_key, [PACKET_ACTION, ""]).value()
        assert action == FORWARD
        next_hop = npu.get(route_key, [NEXT_HOP_ID, "oid:0x0"]).oid()
        assert next_hop == cpu_port_oid
    finally:
        npu.remove_route(prefix, vrf)


def test_poc_l3_route_ipv4_create_remove(npu, vrf):
    _route_create_remove(npu, vrf, ROUTE_V4)


def test_poc_l3_route_ipv6_create_remove(npu, vrf):
    _route_create_remove(npu, vrf, ROUTE_V6)


def test_poc_l3_route_ipv4_host_create_remove(npu, vrf):
    # Edge case: /32 host route.
    _route_create_remove(npu, vrf, ROUTE_V4_HOST)


def test_poc_l3_route_ipv6_host_create_remove(npu, vrf):
    # Edge case: /128 host route.
    _route_create_remove(npu, vrf, ROUTE_V6_HOST)


def test_poc_l3_nhg_create_remove(npu, port_rif, neighbor_nexthop, next_hop_group):
    # Fixture order matters for teardown: group and members first, then the
    # next hops and neighbors, then the RIF.
    _, nexthop_1 = neighbor_nexthop.create(port_rif, NEIGHBOR_IP, NEIGHBOR_MAC)
    _, nexthop_2 = neighbor_nexthop.create(port_rif, NEIGHBOR_IP_2, NEIGHBOR_MAC_2)

    group_oid = next_hop_group.create()
    member_1 = next_hop_group.add_member(group_oid, nexthop_1)
    member_2 = next_hop_group.add_member(group_oid, nexthop_2)

    for member, nexthop in ((member_1, nexthop_1), (member_2, nexthop_2)):
        group_attr = "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_NEXT_HOP_GROUP_ID"
        nexthop_attr = "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_NEXT_HOP_ID"
        assert npu.get(member, [group_attr]).oid() == group_oid
        assert npu.get(member, [nexthop_attr]).oid() == nexthop

    # Members go before the group they belong to
    next_hop_group.remove(member_2)
    next_hop_group.remove(member_1)
    next_hop_group.remove(group_oid)


def test_poc_l3_route_attr_update(npu, vrf):
    # Model: upstream test_route_update (without traffic). Full round trip:
    # set DROP and read it back, then restore FORWARD and read it back.
    npu.create_route(ROUTE_V4, vrf, _cpu_port_oid(npu), [PACKET_ACTION, FORWARD])
    try:
        route_key = npu._route_entry_key(vrf, ROUTE_V4)
        npu.set(route_key, [PACKET_ACTION, DROP])
        assert npu.get(route_key, [PACKET_ACTION, ""]).value() == DROP
        npu.set(route_key, [PACKET_ACTION, FORWARD])
        assert npu.get(route_key, [PACKET_ACTION, ""]).value() == FORWARD
    finally:
        npu.remove_route(ROUTE_V4, vrf)


def test_poc_l3_route_nexthop_change(npu, vrf, port_rif, neighbor_nexthop):
    # Same sequence as upstream test_route_update, but without packets (Level 1).
    # The route must be removed in the test: it uses the next hops that
    # neighbor_nexthop removes at teardown.
    _, nexthop_1 = neighbor_nexthop.create(port_rif, NEIGHBOR_IP, NEIGHBOR_MAC)
    _, nexthop_2 = neighbor_nexthop.create(port_rif, NEIGHBOR_IP_2, NEIGHBOR_MAC_2)

    npu.create_route(ROUTE_V4, vrf, nexthop_1)
    try:
        route_key = npu._route_entry_key(vrf, ROUTE_V4)
        assert npu.get(route_key, [NEXT_HOP_ID, "oid:0x0"]).oid() == nexthop_1

        npu.set(route_key, [NEXT_HOP_ID, nexthop_2])
        assert npu.get(route_key, [NEXT_HOP_ID, "oid:0x0"]).oid() == nexthop_2
    finally:
        npu.remove_route(ROUTE_V4, vrf)


def test_poc_l3_vlan_rif_create_remove(npu, vlan_rif):
    # Create a VLAN and a VLAN RIF on it, read TYPE and VLAN_ID; the fixture
    # removes the RIF and then the VLAN. A member-less VLAN RIF is accepted on
    # saivs, saivpp and saivs-thrift.
    rif_type = npu.get(vlan_rif.rif, ["SAI_ROUTER_INTERFACE_ATTR_TYPE"]).value()
    assert rif_type == "SAI_ROUTER_INTERFACE_TYPE_VLAN"
    assert npu.get(vlan_rif.rif, ["SAI_ROUTER_INTERFACE_ATTR_VLAN_ID"]).oid() == vlan_rif.vlan


def test_poc_l3_ipv6_neighbor_create_remove(npu, port_rif, neighbor_nexthop):
    # IPv6 neighbor on a port RIF: read DST_MAC_ADDRESS, then remove it.
    # The next hop is created too, as in the IPv4 test. Same MAC placeholder.
    neighbor_key, nexthop_oid = neighbor_nexthop.create(port_rif, NEIGHBOR_IP_V6, NEIGHBOR_MAC)
    mac = npu.get(neighbor_key, ["SAI_NEIGHBOR_ENTRY_ATTR_DST_MAC_ADDRESS", "00:00:00:00:00:00"]).value()
    assert mac.lower() == NEIGHBOR_MAC
    neighbor_nexthop.remove(nexthop_oid)
    neighbor_nexthop.remove(neighbor_key)


@pytest.mark.negative
def test_poc_l3_route_duplicate_rejected(npu, vrf):
    # Adding the same route twice fails. saivs, saivpp and saivs-thrift all return
    # SAI_STATUS_ITEM_ALREADY_EXISTS, so the exact status is asserted. A target
    # that deviates is recorded in its profile under expected_gaps.
    cpu_port_oid = _cpu_port_oid(npu)
    npu.create_route(ROUTE_V4, vrf, cpu_port_oid, [PACKET_ACTION, FORWARD])
    try:
        route_key = npu._route_entry_key(vrf, ROUTE_V4)
        # npu.create_route has no do_assert option, so call npu.create directly.
        # Fresh attribute list: the client rewrites list items in place.
        result = npu.create(route_key, [NEXT_HOP_ID, cpu_port_oid, PACKET_ACTION, FORWARD], False)
        assert _status(result) == "SAI_STATUS_ITEM_ALREADY_EXISTS"
    finally:
        npu.remove_route(ROUTE_V4, vrf)


@pytest.mark.negative
def test_poc_l3_route_invalid_nexthop_rejected(npu, vrf):
    # The VRF OID is a well-formed, existing OID of a type that
    # SAI_ROUTE_ENTRY_ATTR_NEXT_HOP_ID does not accept (sairoute.h lists NEXT_HOP,
    # NEXT_HOP_GROUP, ROUTER_INTERFACE and PORT). All three targets return
    # SAI_STATUS_INVALID_PARAMETER (verified on saivs, saivpp and saivs-thrift,
    # 21 Oct 2026), so the exact status is asserted.
    # Note: a RIF OID is a valid next hop id for a route; do not use one here.
    route_key = npu._route_entry_key(vrf, ROUTE_V4)
    status = _status(npu.create(route_key, [NEXT_HOP_ID, vrf], False))
    try:
        assert status == "SAI_STATUS_INVALID_PARAMETER"
    finally:
        if status == SUCCESS:  # nothing must be left behind
            npu.remove(route_key)


@pytest.mark.negative
def test_poc_l3_nexthop_in_use_rejected(npu, vrf, port_rif, neighbor_nexthop):
    _, nexthop_oid = neighbor_nexthop.create(port_rif, NEIGHBOR_IP, NEIGHBOR_MAC)
    npu.create_route(ROUTE_V4, vrf, nexthop_oid)
    try:
        status = neighbor_nexthop.remove(nexthop_oid, do_assert=False)
        assert status == "SAI_STATUS_OBJECT_IN_USE"
    finally:
        # The route must go before the fixture removes the next hop
        npu.remove_route(ROUTE_V4, vrf)


def test_poc_l3_route_ipv4_default_create_remove(npu):
    # Edge case: 0.0.0.0/0 default route.
    # Placed LAST in the file: on saivpp, syncd stops responding after the
    # remove of this route, which would corrupt all subsequent tests. Putting
    # it last means no other test is affected. Recorded as a gap in saivpp.json.
    # On saivs and saivs-thrift this passes normally.
    #
    # This test does NOT use the vrf fixture: if remove_route hangs syncd, the
    # fixture teardown would also time out and further corrupt the session.
    # Both removals use do_assert=False so the test completes cleanly on all
    # targets regardless of whether syncd responds.
    vrf_oid = npu.create(SaiObjType.VIRTUAL_ROUTER, [])
    route_created = False
    try:
        npu.create_route(ROUTE_V4_DEFAULT, vrf_oid, _cpu_port_oid(npu), [PACKET_ACTION, FORWARD])
        route_created = True
        route_key = npu._route_entry_key(vrf_oid, ROUTE_V4_DEFAULT)
        assert npu.get(route_key, [PACKET_ACTION, ""]).value() == FORWARD
        assert npu.get(route_key, [NEXT_HOP_ID, "oid:0x0"]).oid() == _cpu_port_oid(npu)
    finally:
        if route_created:
            npu.remove(npu._route_entry_key(vrf_oid, ROUTE_V4_DEFAULT), do_assert=False)
        npu.remove(vrf_oid, do_assert=False)
