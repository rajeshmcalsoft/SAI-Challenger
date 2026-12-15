"""
Track B (L3 unicast routing) fixtures.

Each fixture creates what a test needs, hands it over, and undoes it in
reverse order afterwards, even if the test fails. The SAI calls are copied
from upstream: tests/ut/test_vrf_ut.py (VRF), tests/test_vrf.py::test_rif_create_remove
(port RIF), tests/native/test_route.py::test_route_update (neighbor, next hop),
tests/native/test_route.py::TestSviNeighbor (VLAN RIF) and
tests/test_dc_t1.py::test_basic_route (route).
"""

from contextlib import ExitStack, contextmanager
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


PVID = "SAI_PORT_ATTR_PORT_VLAN_ID"
BP_ADMIN_STATE = "SAI_BRIDGE_PORT_ATTR_ADMIN_STATE"
TAGGING_MODE = "SAI_VLAN_MEMBER_ATTR_VLAN_TAGGING_MODE"


def _read_or(npu, oid, attr, fallback):
    """Value of attr on oid, or fallback if the get does not return SAI_STATUS_SUCCESS."""
    status, data = npu.get(oid, [attr], False)
    if status != "SAI_STATUS_SUCCESS" or data is None:  # the thrift client returns None data on failure
        return fallback
    return data.value()


def _bridging_state(npu, port_oid, bp_oid, member_oid):
    """
    The port's default-VLAN bridging state before it becomes a routed port, so
    the exit step can put back what was there. If a value cannot be read, the
    value npu.init sets up is used instead (it adds each bridge port to the
    default VLAN untagged, and the port PVID is the default VLAN id).
    """
    return SimpleNamespace(
        pvid=_read_or(npu, port_oid, PVID, npu.default_vlan_id),
        tagging=_read_or(npu, member_oid, TAGGING_MODE, "SAI_VLAN_TAGGING_MODE_UNTAGGED"),
        bp_admin=_read_or(npu, bp_oid, BP_ADMIN_STATE, "true"),
    )


@contextmanager
def port_rif_ctx(npu, vrf_oid, port_idx, attrs=()):
    """
    Turn port `port_idx` (an index from poc_ports()) into a routed port in VRF
    `vrf_oid`. On exit the port is put back into the default VLAN with the PVID,
    tagging mode and bridge port admin state it had before.

    `attrs` is a flat [name, value, ...] list of extra RIF create attributes.

    Yields SimpleNamespace(oid=<rif oid>, port=<port oid>, remove=<callable>).
    remove() removes the RIF; the exit step then does not remove it again, so a
    test can check the removal itself.

    Each exit step runs even if an earlier one fails (for example a RIF remove
    rejected as in use), so the port is always put back into the default VLAN;
    the first failure is raised afterwards.
    """
    port_oid = npu.port_oids[port_idx]
    bp_oid = npu.dot1q_bp_oids[port_idx]
    member_oid = npu.get_vlan_member(npu.default_vlan_oid, bp_oid)
    assert member_oid is not None, f"bridge port {bp_oid} is not a member of the default VLAN"
    original = _bridging_state(npu, port_oid, bp_oid, member_oid)
    bp_state = SimpleNamespace(removed=False)  # True while the port has no bridge port
    rif = None

    def remove():
        npu.remove(rif.oid)
        rif.oid = None

    def remove_rif_if_present():
        if rif is not None and rif.oid is not None:
            npu.remove(rif.oid)

    def recreate_bridge_port():
        new_bp_oid = npu.create(
            SaiObjType.BRIDGE_PORT,
            [
                "SAI_BRIDGE_PORT_ATTR_TYPE", "SAI_BRIDGE_PORT_TYPE_PORT",
                "SAI_BRIDGE_PORT_ATTR_PORT_ID", port_oid,
                BP_ADMIN_STATE, original.bp_admin,
            ],
        )
        # Keep the npu's bridge port list in sync with the new bridge port
        npu.dot1q_bp_oids[port_idx] = new_bp_oid
        bp_state.removed = False

    def recreate_vlan_member():
        # The old bridge port if it was never removed, else the re-created one.
        # Skipped if the bridge port was removed but not re-created: there is
        # no bridge port to add, and that failure is already raised.
        if not bp_state.removed:
            npu.create_vlan_member(npu.default_vlan_oid, npu.dot1q_bp_oids[port_idx], original.tagging)

    # ExitStack runs the callbacks last-registered-first, each one even if a
    # later-registered one raised. A step is registered only once the change it
    # undoes has happened.
    with ExitStack() as undo:
        # A port must leave the default VLAN and its bridge port before it can have a RIF
        npu.remove(member_oid)
        undo.callback(npu.set, port_oid, [PVID, original.pvid])  # runs last
        undo.callback(recreate_vlan_member)

        # saibridge.h (SAI_BRIDGE_PORT_ATTR_ADMIN_STATE): set admin state false,
        # flush the FDB entries, then remove.
        with ExitStack() as bp_undo:
            npu.set(bp_oid, [BP_ADMIN_STATE, "false"])
            bp_undo.callback(npu.set, bp_oid, [BP_ADMIN_STATE, original.bp_admin])
            npu.flush_fdb_entries(
                npu.switch_oid,
                ["SAI_FDB_FLUSH_ATTR_ENTRY_TYPE", "SAI_FDB_FLUSH_ENTRY_TYPE_DYNAMIC",
                 "SAI_FDB_FLUSH_ATTR_BRIDGE_PORT_ID", bp_oid],
            )
            npu.remove(bp_oid)
            bp_state.removed = True
            bp_undo.pop_all()  # the bridge port is gone: no admin state to set back
        undo.callback(recreate_bridge_port)

        create_attrs = [
            "SAI_ROUTER_INTERFACE_ATTR_TYPE", "SAI_ROUTER_INTERFACE_TYPE_PORT",
            "SAI_ROUTER_INTERFACE_ATTR_PORT_ID", port_oid,
            "SAI_ROUTER_INTERFACE_ATTR_VIRTUAL_ROUTER_ID", vrf_oid,
        ] + list(attrs)
        # npu.create(..., False) returns (status, vid); the vid is not valid unless SUCCESS
        status, rif_oid = npu.create(SaiObjType.ROUTER_INTERFACE, create_attrs, False)
        assert status == "SAI_STATUS_SUCCESS", f"port RIF create with {create_attrs}: {status}"
        rif = SimpleNamespace(oid=rif_oid, port=port_oid, remove=remove)
        undo.callback(remove_rif_if_present)  # runs first
        yield rif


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


# RIF fixtures that neighbor_nexthop can be used with
RIF_FIXTURES = ("port_rif", "vlan_rif")


def _assert_set_up_before(request, names):
    """
    Fail if the test uses one of the fixtures `names` and it is not set up yet.

    pytest tears fixtures down in the reverse order of setup, so a fixture set
    up later would be torn down first, while this fixture's objects still use
    it. item.funcargs holds the fixtures set up so far for the test.

    Limit: item.funcargs holds only fixtures listed as test arguments, not
    those set up as another fixture's dependency. A RIF fixture pulled in
    only that way would fail this check even if set up in time; list the RIF
    fixture as a test argument, before this one.
    """
    late = [n for n in names if n in request.fixturenames and n not in request.node.funcargs]
    assert not late, (
        f"{request.fixturename} is set up before {late}, so they would be torn down before it: "
        f"list {late} before {request.fixturename} (and before route or next_hop_group) in the test arguments"
    )


@pytest.fixture
def neighbor_nexthop(npu, request):
    """
    Helper object for neighbors and next hops on a RIF:

      neighbor_nexthop.create_neighbor(rif_oid, ip, mac, attrs=()) -> neighbor_key
          Creates a neighbor entry for `ip` on the RIF with DST_MAC_ADDRESS `mac`
          and any extra attributes in `attrs` (flat [name, value, ...] list).
      neighbor_nexthop.create_nexthop(rif_oid, ip, attrs=()) -> nexthop_oid
          Creates an IP next hop for `ip` on the RIF, plus any extra attributes.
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
    torn down after this one; the setup fails with a message if it is not.
    """
    _assert_set_up_before(request, RIF_FIXTURES)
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

    def remove(handle, do_assert=True):
        status = npu.remove(handle, do_assert)
        if status == "SAI_STATUS_SUCCESS":
            created.remove(handle)
        return status

    try:
        yield SimpleNamespace(create_neighbor=create_neighbor, create_nexthop=create_nexthop, remove=remove)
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
def route(npu, vrf, next_hop_group):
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
    hop, a next hop group or a RIF, so it must go before them. It depends on
    `vrf` so that the VRF the routes are in is torn down after it; the RIF
    order is checked by `neighbor_nexthop`.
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
