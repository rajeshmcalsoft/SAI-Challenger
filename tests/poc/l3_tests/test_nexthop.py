"""Track B (L3): next hop tests (sainexthop.h). Collected through tests/poc/test_poc_l3.py; run them from there (select with -k)."""

import pytest
from saichallenger.common.sai_data import SaiObjType

from ..lib.l3 import assert_oid_removed
from .common import (
    IP_FAMILIES,
    NEIGHBOR_IP,
    NEIGHBOR_IP_V6,
    NEXT_HOP_ID,
    NULL_OID,
    ROUTE_V4,
    ROUTE_V6,
    SUCCESS,
)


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
