"""Track B (L3): neighbor tests (saineighbor.h). Collected through tests/poc/test_poc_l3.py; run them from there (select with -k)."""

import pytest

from .common import DROP, FORWARD, IP_FAMILIES, NEIGHBOR_MAC, NEIGHBOR_MAC_2, SUCCESS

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
