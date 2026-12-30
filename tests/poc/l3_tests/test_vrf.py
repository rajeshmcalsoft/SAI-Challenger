"""Track B (L3): virtual router tests (saivirtualrouter.h). Collected through tests/poc/test_poc_l3.py; run them from there (select with -k)."""

import pytest
from saichallenger.common.sai_data import SaiObjType

from ..lib.l3 import assert_oid_removed
from .common import DROP, SUCCESS, TRAP, D, _assert_src_mac_not_switch_mac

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
