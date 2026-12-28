# ruff: noqa: F811  (imported pytest fixtures are used as test arguments)
"""Track B (L3 unicast routing): Level 1 (control plane) tests for VRF and port RIF."""

import pytest

from .l3_tests.common import (
    DROP,
    FORWARD,
    NEIGHBOR_IP,
    NEIGHBOR_IP_2,
    NEIGHBOR_IP_V6,
    NEIGHBOR_MAC,
    NEIGHBOR_MAC_2,
    NEXT_HOP_ID,
    NULL_OID,
    PACKET_ACTION,
    ROUTE_V4,
    ROUTE_V4_DEFAULT,
    ROUTE_V4_HOST,
    ROUTE_V6,
    ROUTE_V6_DEFAULT,
    ROUTE_V6_HOST,
    SUCCESS,
    TRAP,
)
from .lib.l3 import (
    neighbor_nexthop,  # noqa: F401  (pytest fixture)
    next_hop_group,  # noqa: F401  (pytest fixture)
    port_rif,  # noqa: F401  (pytest fixture)
    route,  # noqa: F401  (pytest fixture)
    vlan_rif,  # noqa: F401  (pytest fixture)
    vrf,  # noqa: F401  (pytest fixture)
)

pytestmark = pytest.mark.l3

from .l3_tests.test_vrf import (  # noqa: F401, I001  (collected here; name order is run order, do not sort)
    test_poc_l3_vrf_default_attrs,
    test_poc_l3_vrf_set_readback,
    test_poc_l3_vrf_create_with_attrs,
    test_poc_l3_vrf_remove,
)
from .l3_tests.test_router_interface import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_port_rif_create_attrs,
    test_poc_l3_port_rif_default_attrs,
    test_poc_l3_port_rif_src_mac_default_from_vrf,
    test_poc_l3_port_rif_set_readback,
    test_poc_l3_port_rif_create_with_attrs,
    test_poc_l3_port_rif_remove,
    test_poc_l3_port_rif_port_restored,
)
from .l3_tests.test_neighbor import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_neighbor_create_attrs,
    test_poc_l3_neighbor_default_attrs,
    test_poc_l3_neighbor_set_readback,
    test_poc_l3_neighbor_create_with_attrs,
    test_poc_l3_neighbor_remove,
)
from .l3_tests.test_nexthop import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_nexthop_create_attrs,
    test_poc_l3_nexthop_default_attrs,
    test_poc_l3_nexthop_set_readback,
    test_poc_l3_nexthop_remove,
)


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

from .l3_tests.test_next_hop_group import (  # noqa: F401, I001  (collected here; name order is run order, do not sort)
    test_poc_l3_nhg_create_attrs,
    test_poc_l3_nhg_default_attrs,
    test_poc_l3_nhg_members,
    test_poc_l3_nhg_member_create_attrs,
    test_poc_l3_nhg_member_default_attrs,
    test_poc_l3_nhg_member_set_readback,
    test_poc_l3_nhg_member_create_with_attrs,
    test_poc_l3_nhg_remove,
    test_poc_l3_nhg_member_remove,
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


from .l3_tests.test_router_interface import (  # noqa: F401, I001  (collected here; name order is run order, do not sort)
    test_poc_l3_vlan_rif_create_attrs,
    test_poc_l3_vlan_rif_default_attrs,
    test_poc_l3_vlan_rif_src_mac_default_from_vrf,
    test_poc_l3_vlan_rif_set_readback,
    test_poc_l3_vlan_rif_create_with_attrs,
    test_poc_l3_vlan_rif_remove,
)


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


from .l3_tests.test_nexthop import (  # noqa: F401, I001  (collected here; name order is run order, do not sort)
    test_poc_l3_nexthop_in_use_rejected,
    test_poc_l3_nexthop_remove_after_route_removed,
)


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
