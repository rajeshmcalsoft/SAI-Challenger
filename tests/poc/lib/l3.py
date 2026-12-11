"""
Track B (L3 unicast routing) fixtures.

Each fixture creates what a test needs, hands it over, and undoes it in
reverse order afterwards, even if the test fails. The SAI calls are copied
from upstream: tests/ut/test_vrf_ut.py (VRF), tests/test_vrf.py::test_rif_create_remove
(port RIF), tests/native/test_route.py::test_route_update (neighbor, next hop),
tests/native/test_route.py::TestSviNeighbor (VLAN RIF) and
tests/test_dc_t1.py::test_basic_route (route).
"""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from saichallenger.common.sai_data import SaiObjType

from . import data

D = data.load("l3")  # test-chosen values: tests/poc/data/l3.json


def _remove_all(npu, handles):
    """Remove handles in reverse order; try all, then raise the first failure."""
    first_error = None
    for handle in reversed(handles):
        try:
            npu.remove(handle)
        except Exception as err:  # noqa: BLE001
            if first_error is None:
                first_error = err
    if first_error is not None:
        raise first_error


def _listed(npu, obj_type):
    """OIDs of every object of obj_type that the client reports (npu.get_object_key)."""
    return npu.get_object_key(obj_type).get(obj_type.name, [])


def assert_oid_removed(npu, obj_type, oid, remove):
    """
    Call remove() and check that the object with this OID is gone.

    The object must be listed before the remove (positive control), so a client
    that cannot list objects fails here instead of passing the second check
    without testing anything. A get on a removed OID is not used: a client may
    reject the OID itself before the get reaches the target.
    """
    before = _listed(npu, obj_type)
    assert oid in before, f"{oid} not listed among {obj_type.name} objects before remove: {before}"
    remove()
    after = _listed(npu, obj_type)
    assert oid not in after, f"{oid} still listed among {obj_type.name} objects after remove: {after}"


@pytest.fixture
def vrf(npu):
    """Create a non-default VRF, yield its OID, remove it afterwards."""
    vrf_oid = npu.create(SaiObjType.VIRTUAL_ROUTER, [])
    assert vrf_oid != "oid:0x0"
    try:
        yield vrf_oid
    finally:
        npu.remove(vrf_oid)


@contextmanager
def port_rif_ctx(npu, vrf_oid, port_idx, attrs=()):
    """
    Turn port `port_idx` (an index from poc_ports()) into a routed port in VRF
    `vrf_oid`. On exit the port is put back into the default VLAN.

    `attrs` is a flat [name, value, ...] list of extra RIF create attributes.

    Yields SimpleNamespace(oid=<rif oid>, port=<port oid>, remove=<callable>).
    remove() removes the RIF; the exit step then does not remove it again, so a
    test can check the removal itself.
    """
    port_oid = npu.port_oids[port_idx]
    bp_oid = npu.dot1q_bp_oids[port_idx]

    vlan_member_removed = False
    bridge_port_removed = False
    rif = None

    def remove():
        npu.remove(rif.oid)
        rif.oid = None

    try:
        # A port must leave the default VLAN and its bridge port before it can have a RIF
        npu.remove_vlan_member(npu.default_vlan_oid, bp_oid)
        vlan_member_removed = True

        # saibridge.h (SAI_BRIDGE_PORT_ATTR_ADMIN_STATE): set admin state false,
        # flush the FDB entries, then remove. npu.remove_bridge_port does these steps.
        npu.remove_bridge_port(bp_oid)
        bridge_port_removed = True

        create_attrs = [
            "SAI_ROUTER_INTERFACE_ATTR_TYPE", "SAI_ROUTER_INTERFACE_TYPE_PORT",
            "SAI_ROUTER_INTERFACE_ATTR_PORT_ID", port_oid,
            "SAI_ROUTER_INTERFACE_ATTR_VIRTUAL_ROUTER_ID", vrf_oid,
        ] + list(attrs)
        # npu.create(..., False) returns (status, vid); the vid is not valid unless SUCCESS
        status, rif_oid = npu.create(SaiObjType.ROUTER_INTERFACE, create_attrs, False)
        assert status == "SAI_STATUS_SUCCESS", f"port RIF create with {create_attrs}: {status}"
        rif = SimpleNamespace(oid=rif_oid, port=port_oid, remove=remove)
        yield rif
    finally:
        # Undo only the steps that actually happened, in reverse order
        if rif is not None and rif.oid is not None:
            npu.remove(rif.oid)

        if bridge_port_removed:
            new_bp_oid = npu.create(
                SaiObjType.BRIDGE_PORT,
                [
                    "SAI_BRIDGE_PORT_ATTR_TYPE", "SAI_BRIDGE_PORT_TYPE_PORT",
                    "SAI_BRIDGE_PORT_ATTR_PORT_ID", port_oid,
                    "SAI_BRIDGE_PORT_ATTR_ADMIN_STATE", "true",
                ],
            )
            # Keep the npu's bridge port list in sync with the new bridge port
            npu.dot1q_bp_oids[port_idx] = new_bp_oid
            bp_oid = new_bp_oid

        if vlan_member_removed:
            npu.create_vlan_member(
                npu.default_vlan_oid, bp_oid, "SAI_VLAN_TAGGING_MODE_UNTAGGED"
            )
            npu.set(port_oid, ["SAI_PORT_ATTR_PORT_VLAN_ID", npu.default_vlan_id])


@pytest.fixture
def port_rif(npu, vrf, poc_ports):
    """
    Turn the first profile port (poc_ports(1)) into a routed port in the `vrf` VRF
    and yield the RIF OID. Afterwards the port is put back into the default VLAN.
    """
    # poc_ports(n) returns port indices usable in npu.port_oids and npu.dot1q_bp_oids
    with port_rif_ctx(npu, vrf, poc_ports(1)[0]) as rif:
        yield rif.oid


@contextmanager
def vlan_rif_ctx(npu, vrf_oid, attrs=()):
    """
    Create VLAN D.vlan_rif.vlan_id and a VLAN-type RIF on it in VRF `vrf_oid`.
    On exit the RIF is removed, then the VLAN, even if the test fails.

    `attrs` is a flat [name, value, ...] list of extra RIF create attributes.

    Yields SimpleNamespace(oid=<rif oid>, vlan=<vlan oid>, remove=<callable>).
    remove() removes the RIF; the exit step then does not remove it again, so a
    test can check the removal itself.

    No bridge ports or VLAN members are created, because Level 1 needs no
    forwarding (upstream TestSviNeighbor adds members because it sends packets).
    """
    vlan_oid = npu.create(SaiObjType.VLAN, ["SAI_VLAN_ATTR_VLAN_ID", D.vlan_rif.vlan_id])
    rif = None

    def remove():
        # Forget the OID first, so a failed remove is not retried on exit
        oid, rif.oid = rif.oid, None
        npu.remove(oid)

    try:
        create_attrs = [
            "SAI_ROUTER_INTERFACE_ATTR_VIRTUAL_ROUTER_ID", vrf_oid,
            "SAI_ROUTER_INTERFACE_ATTR_TYPE", "SAI_ROUTER_INTERFACE_TYPE_VLAN",
            "SAI_ROUTER_INTERFACE_ATTR_VLAN_ID", vlan_oid,
        ] + list(attrs)
        # npu.create(..., False) returns (status, vid); the vid is not valid unless SUCCESS
        status, rif_oid = npu.create(SaiObjType.ROUTER_INTERFACE, list(create_attrs), False)
        assert status == "SAI_STATUS_SUCCESS", f"VLAN RIF create with {create_attrs}: {status}"
        rif = SimpleNamespace(oid=rif_oid, vlan=vlan_oid, remove=remove)
        yield rif
    finally:
        # The VLAN is removed even if the RIF remove fails
        try:
            if rif is not None and rif.oid is not None:
                npu.remove(rif.oid)
        finally:
            npu.remove(vlan_oid)


@pytest.fixture
def vlan_rif(npu, vrf):
    """
    Create a VLAN and a VLAN-type RIF on it in the `vrf` VRF (vlan_rif_ctx).
    Yields SimpleNamespace(oid=<rif oid>, vlan=<vlan oid>, remove=<callable>).
    """
    with vlan_rif_ctx(npu, vrf) as rif:
        yield rif


@pytest.fixture
def neighbor_nexthop(npu):
    """
    Helper object for neighbors and next hops on a RIF:

      neighbor_nexthop.create_neighbor(rif_oid, ip, mac, attrs=()) -> neighbor_key
          Creates a neighbor entry for `ip` on the RIF with DST_MAC_ADDRESS `mac`
          and any extra attributes in `attrs` (flat [name, value, ...] list).
      neighbor_nexthop.create_nexthop(rif_oid, ip, attrs=()) -> nexthop_oid
          Creates an IP next hop for `ip` on the RIF, plus any extra attributes.
      neighbor_nexthop.create(rif_oid, ip, mac) -> (neighbor_key, nexthop_oid)
          create_neighbor() then create_nexthop(). Kept for tests that are not
          refined yet; to be removed once no test uses it.
      All can be called more than once per test (e.g. two next hops on one RIF).
      neighbor_nexthop.remove(handle, do_assert=True) -> status
          Removes a neighbor key or next hop OID that was created here. The
          handle is forgotten only if the removal succeeded, so a rejected
          removal (do_assert=False, e.g. SAI_STATUS_OBJECT_IN_USE) is still
          cleaned up at teardown.

    Order follows upstream test_route_update: neighbor first, then next hop.
    Teardown removes whatever is left in reverse order of creation, even if the
    test fails part way.

    Objects that depend on these (routes, next hop group members) must be removed
    by the test, or by a fixture that depends on this one, before teardown runs;
    otherwise the next hop removal is rejected as in use. The RIF fixture must be
    set up before this one (list it first in the test arguments) so that it is
    torn down after this one.
    """
    created = []  # handles in creation order: neighbor keys and next hop OIDs

    def create_neighbor(rif_oid, ip, mac, attrs=()):
        # `attrs` is a flat [name, value, ...] list of extra neighbor create attributes
        neighbor_key = npu._neighbor_entry_key(rif_oid, ip)
        create_attrs = ["SAI_NEIGHBOR_ENTRY_ATTR_DST_MAC_ADDRESS", mac] + list(attrs)
        status, _ = npu.create(neighbor_key, create_attrs, False)
        assert status == "SAI_STATUS_SUCCESS", f"neighbor create with {create_attrs}: {status}"
        created.append(neighbor_key)
        return neighbor_key

    def create_nexthop(rif_oid, ip, attrs=()):
        # `attrs` is a flat [name, value, ...] list of extra next hop create attributes
        create_attrs = [
            "SAI_NEXT_HOP_ATTR_TYPE", "SAI_NEXT_HOP_TYPE_IP",
            "SAI_NEXT_HOP_ATTR_IP", ip,
            "SAI_NEXT_HOP_ATTR_ROUTER_INTERFACE_ID", rif_oid,
        ] + list(attrs)
        # npu.create(..., False) returns (status, vid); the vid is not valid unless SUCCESS
        status, nexthop_oid = npu.create(SaiObjType.NEXT_HOP, create_attrs, False)
        assert status == "SAI_STATUS_SUCCESS", f"next hop create with {create_attrs}: {status}"
        created.append(nexthop_oid)
        return nexthop_oid

    def create(rif_oid, ip, mac):
        # Kept for tests not yet refined; remove once none use it
        return create_neighbor(rif_oid, ip, mac), create_nexthop(rif_oid, ip)

    def remove(handle, do_assert=True):
        status = npu.remove(handle, do_assert)
        if status == "SAI_STATUS_SUCCESS":
            created.remove(handle)
        return status

    try:
        yield SimpleNamespace(
            create_neighbor=create_neighbor, create_nexthop=create_nexthop, create=create, remove=remove
        )
    finally:
        _remove_all(npu, created)


@pytest.fixture
def next_hop_group(npu, neighbor_nexthop):
    """
    Helper object for next hop groups:

      next_hop_group.create(group_type=DYNAMIC_UNORDERED_ECMP) -> group_oid
          Creates a group of `group_type` (SAI_NEXT_HOP_GROUP_TYPE_* value).
          Asserts SAI_STATUS_SUCCESS.
      next_hop_group.add_member(group_oid, nexthop_oid, attrs=()) -> member_oid
          Creates a member of the group for the next hop, plus any extra
          attributes in `attrs` (flat [name, value, ...] list). Asserts
          SAI_STATUS_SUCCESS.
      next_hop_group.remove(handle, do_assert=True) -> status
          Removes a group or member created here. The handle is forgotten only
          if the removal succeeded, so a rejected removal is still cleaned up
          at teardown.

    Teardown removes whatever is left in reverse order (members before their
    group). It depends on `neighbor_nexthop` only so that pytest tears this
    fixture down first: members reference next hops, so they must go first.

    The default group type is the one used by upstream tests/api/test_next_hop_group.py.
    """
    created = []  # group and member OIDs in creation order

    def create(group_type="SAI_NEXT_HOP_GROUP_TYPE_DYNAMIC_UNORDERED_ECMP"):
        create_attrs = ["SAI_NEXT_HOP_GROUP_ATTR_TYPE", group_type]
        # npu.create(..., False) returns (status, vid); the vid is not valid unless SUCCESS
        status, group_oid = npu.create(SaiObjType.NEXT_HOP_GROUP, list(create_attrs), False)
        assert status == "SAI_STATUS_SUCCESS", f"next hop group create with {create_attrs}: {status}"
        created.append(group_oid)
        return group_oid

    def add_member(group_oid, nexthop_oid, attrs=()):
        create_attrs = [
            "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_NEXT_HOP_GROUP_ID", group_oid,
            "SAI_NEXT_HOP_GROUP_MEMBER_ATTR_NEXT_HOP_ID", nexthop_oid,
        ] + list(attrs)
        status, member_oid = npu.create(SaiObjType.NEXT_HOP_GROUP_MEMBER, list(create_attrs), False)
        assert status == "SAI_STATUS_SUCCESS", f"next hop group member create with {create_attrs}: {status}"
        created.append(member_oid)
        return member_oid

    def remove(handle, do_assert=True):
        status = npu.remove(handle, do_assert)
        if status == "SAI_STATUS_SUCCESS":
            created.remove(handle)
        return status

    try:
        yield SimpleNamespace(create=create, add_member=add_member, remove=remove)
    finally:
        _remove_all(npu, created)


@pytest.fixture
def route(npu, next_hop_group):
    """
    Helper object for route entries:

      route.create(vrf_oid, prefix, attrs=()) -> route_key
          Creates a route entry for `prefix` in the VRF with the attributes in
          `attrs` (flat [name, value, ...] list; all route attributes are
          optional in sairoute.h). Asserts SAI_STATUS_SUCCESS.
      route.remove(route_key, do_assert=True) -> status
          Removes a route created here. The key is forgotten only if the
          removal succeeded, so a rejected removal is still cleaned up at
          teardown.

    Teardown removes whatever routes are left, even if the test fails. It
    depends on `next_hop_group` (which depends on `neighbor_nexthop`) only so
    that pytest tears this fixture down first: a route can reference a next
    hop, a next hop group or a RIF, so it must go before them. The VRF and RIF
    fixtures must be listed before this one in the test arguments so that they
    are torn down after it.
    """
    created = []  # route keys in creation order

    def create(vrf_oid, prefix, attrs=()):
        route_key = npu._route_entry_key(vrf_oid, prefix)
        create_attrs = list(attrs)
        # A copy goes to the client: it rewrites list items in place.
        status, _ = npu.create(route_key, list(create_attrs), False)
        assert status == "SAI_STATUS_SUCCESS", f"route {prefix} create with {create_attrs}: {status}"
        created.append(route_key)
        return route_key

    def remove(route_key, do_assert=True):
        status = npu.remove(route_key, do_assert)
        if status == "SAI_STATUS_SUCCESS":
            created.remove(route_key)
        return status

    try:
        yield SimpleNamespace(create=create, remove=remove)
    finally:
        _remove_all(npu, created)
