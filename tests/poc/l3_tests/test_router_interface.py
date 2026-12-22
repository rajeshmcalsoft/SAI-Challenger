"""Track B (L3): router interface tests (sairouterinterface.h). Collected through tests/poc/test_poc_l3.py; run them from there (select with -k)."""

import pytest
from saichallenger.common.sai_data import SaiObjType

from ..lib.l3 import assert_oid_removed, port_rif_ctx, vlan_rif_ctx
from .common import DROP, FORWARD, SUCCESS, TRAP, D, _assert_src_mac_not_switch_mac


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
