"""Track B (L3): next hop group tests (sainexthopgroup.h). Collected through tests/poc/test_poc_l3.py; run them from there (select with -k)."""

import pytest
from saichallenger.common.sai_data import SaiObjType

from ..lib.l3 import assert_oid_removed
from .common import NEIGHBOR_IP, NEIGHBOR_IP_2, SUCCESS, D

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
