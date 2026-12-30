"""Track C (ACL) PoC tests.

Level 1 (control plane, all targets): create/remove tables and entries, readback, port bind, groups.
Level 2 (needs --traffic, saivpp): TestPocAclDrop (DROP/FORWARD rules) and
TestPocAclPermitPriority (higher priority number wins), TestPocAclTwoTableGroup (one TCP port in
two tables of one group, bound to a port).

Built on lib/acl.py (AclHelper) and the npu fixture; values come from data/ACL.json.
No target checks here: known target bugs are listed in targets/<profile>.json.
The `acl` fixture removes whatever a test left behind, even when the test fails.
"""
import functools
import os
import sys
from types import SimpleNamespace

import pytest

# lib/ sits next to this file; make it importable when the file is run alone.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from saichallenger.common.sai_data import SaiObjType

from lib.acl import OK, PORT_ACL_ATTR, UNBOUND, AclHelper
from lib.params import load

try:
    from ptf.testutils import send_packet, simple_tcp_packet, verify_packet
    PTF_IMPORT_ERROR = None
except ImportError as exc:                    # only needed when packets are sent
    PTF_IMPORT_ERROR = exc

pytestmark = [pytest.mark.acl]

# Every tunable value comes from data/ACL.json (see lib/params.py); nothing is hardcoded here.
_P = load()
_ACLP, _TRAF = _P["acl"], _P["traffic"]
_L1, _DROP, _PRIO = _ACLP["level1"], _ACLP["drop_test"], _ACLP["permit_priority_test"]

BASIC_FIELDS = _ACLP["basic_fields"]
IPV6_FIELDS = _ACLP["ipv6_fields"]
MAC_FIELDS = _ACLP["mac_fields"]

# Level 2 drop test: traffic goes in on IN_IDX and must come out of OUT_IDX.
IN_IDX, OUT_IDX = _TRAF["in_idx"], _TRAF["out_idx"]
DROP_PORT, FWD_PORT, OTHER_PORT = _DROP["drop_port"], _DROP["fwd_port"], _DROP["other_port"]
DROP_PRIO, FWD_PRIO = _DROP["drop_priority"], _DROP["fwd_priority"]
L2_VLAN_ID = _TRAF["vlan_id"]
L2_SRC_MAC = _TRAF["src_mac"]
L2_DST_MAC = _TRAF["dst_mac"]
UNTAGGED = _TRAF["vlan_tagging_mode"]
PVID_ATTR = _TRAF["pvid_attr"]

# Permit-priority test: three TCP destination ports, each tests one thing.
PRIO_PORT = _PRIO["prio_port"]            # DROP (low priority) and FORWARD (high priority): permit must win
CTRL_DROP_PORT = _PRIO["ctrl_drop_port"]  # DROP only: proves the drop entries really work in this table
REVERSE_PORT = _PRIO["reverse_port"]      # FORWARD (low) and DROP (high): drop should win (info only)
LOW_PRIO, HIGH_PRIO = _PRIO["low_prio"], _PRIO["high_prio"]

# How the drop test binds its ACL to the ingress port: "group" binds an ACL table
# group that holds the table (what SONiC does); "table" binds the table directly.
BIND_MODE = _ACLP["bind_mode"]

# Mentor scenarios (empty table, all-drop / all-forward, group hierarchy, negatives).
_SC = _ACLP["scenarios"]
_EMPTY, _ALLP, _HIER, _NEG = _SC["empty_table"], _SC["all_ports"], _SC["hierarchy"], _SC["negative"]
_TTG = _SC["two_table_group"]
_TTM = _SC["two_table_mixed"]
ACTION_PREFIX = "SAI_PACKET_ACTION_"


# TEMPORARY: poc_ports is not in poc/conftest.py yet (Rajesh's task).
# Delete this fixture once his conftest provides it, or it will shadow his.
@pytest.fixture
def poc_ports(npu):
    return npu.port_oids[:_ACLP["poc_ports_count"]]


@pytest.fixture
def acl(npu):
    helper = AclHelper(npu)
    yield helper
    problems = helper.cleanup()
    assert not problems, f"cleanup left objects behind: {problems}"


def read_attr(npu, oid, attr, default=""):
    """Read one attribute and return it as a plain string."""
    data = npu.get(oid, [attr, default])
    value = data.value() if hasattr(data, "value") else data
    return str(value)


def _attempt(problems, label, fn):
    try:
        fn()
    except Exception as exc:                  # noqa: BLE001
        problems.append(f"{label}: {str(exc)[:150]}")


def l2_teardown(npu, s):
    """Undo the L2 setup in reverse order. Safe to call twice; returns problems."""
    problems = []
    for mac in reversed(s.fdb):
        _attempt(problems, f"remove fdb {mac}",
                 lambda m=mac: npu.remove_fdb(s.vlan, m))
    s.fdb = []
    for oid in reversed(s.vlan_members):
        _attempt(problems, "remove vlan member", lambda o=oid: npu.remove(o))
    s.vlan_members = []
    for bp in s.default_removed:
        _attempt(problems, "restore default vlan member",
                 lambda b=bp: npu.create_vlan_member(
                     npu.default_vlan_oid, b, UNTAGGED))
    s.default_removed = []
    for port in s.pvid_changed:
        _attempt(problems, "restore pvid",
                 lambda p=port: npu.set(p, [PVID_ATTR, npu.default_vlan_id]))
    s.pvid_changed = []
    if s.vlan:
        _attempt(problems, "remove vlan", lambda: npu.remove(s.vlan))
        s.vlan = None
    return problems


def l2_setup(npu, s):
    """Put IN_IDX and OUT_IDX into VLAN 10 as untagged members and add one static
    FDB entry per MAC. Everything is recorded in `s` so l2_teardown can undo it,
    even when this stops halfway."""
    s.vlan = npu.create(SaiObjType.VLAN, ["SAI_VLAN_ATTR_VLAN_ID", L2_VLAN_ID])
    for idx in (IN_IDX, OUT_IDX):
        bp, port = npu.dot1q_bp_oids[idx], npu.port_oids[idx]
        npu.remove_vlan_member(npu.default_vlan_oid, bp)
        s.default_removed.append(bp)
        s.vlan_members.append(npu.create_vlan_member(s.vlan, bp, UNTAGGED))
        npu.set(port, [PVID_ATTR, L2_VLAN_ID])
        s.pvid_changed.append(port)
    for mac, idx in ((L2_SRC_MAC, IN_IDX), (L2_DST_MAC, OUT_IDX)):
        npu.create_fdb(s.vlan, mac, npu.dot1q_bp_oids[idx])
        s.fdb.append(mac)


def arrives(dataplane, dport, reverse=False):
    """Send TCP/dport into IN_IDX; True if it comes out of OUT_IDX.
    reverse=True sends the other way: into OUT_IDX, expected out of IN_IDX
    (the FDB knows both MACs, so the path exists in both directions)."""
    src_mac, dst_mac = (L2_DST_MAC, L2_SRC_MAC) if reverse else (L2_SRC_MAC, L2_DST_MAC)
    tx, rx = (OUT_IDX, IN_IDX) if reverse else (IN_IDX, OUT_IDX)
    pkt = simple_tcp_packet(eth_src=src_mac, eth_dst=dst_mac,
                            ip_src=_TRAF["ip_src"], ip_dst=_TRAF["ip_dst"],
                            tcp_sport=_TRAF["tcp_sport"], tcp_dport=dport, ip_ttl=_TRAF["ip_ttl"])
    wait = _TRAF["verify_timeout_s"]
    send_packet(dataplane, tx, pkt)
    try:
        verify_packet(dataplane, pkt, rx, timeout=wait)
        return True
    except AssertionError:
        return False


def tcp_match(dport):
    return [("IP_PROTOCOL", _ACLP["tcp_protocol"], _ACLP["protocol_mask"]),
            ("L4_DST_PORT", str(dport), _ACLP["l4_port_mask"])]


# ------------------------------- Level 1 tests -------------------------------
SUCCESS = OK
L1_PORT, L1_PORT_MASK = _L1["entry_l4_dst_port"], _ACLP["l4_port_mask"]
L1_PRIO, L1_PRIO_READBACK = _L1["drop_entry_priority"], _L1["priority_readback_value"]


# Create an ACL table, then remove it; both must succeed.
def test_poc_acl_table_create_remove(acl):
    """Create an ACL table, then remove it: the basic object life cycle."""
    table = acl.create_table(BASIC_FIELDS)
    assert table != UNBOUND, (
        f"create returned a real object id: expected 'an oid other than oid:0x0', got {table!r}")
    status = acl.remove_table(table)
    assert status == SUCCESS, f"remove status: expected {SUCCESS!r}, got {status!r}"


# Create a table and read its stage back; it must be INGRESS.
def test_poc_acl_table_readback(acl, npu):
    """Create a table and read its stage attribute back from SAI."""
    table = acl.create_table(BASIC_FIELDS, stage="INGRESS", bind_point="PORT")
    stage = read_attr(npu, table, "SAI_ACL_TABLE_ATTR_ACL_STAGE")
    assert "INGRESS" in stage, f"stage readback: {stage}"


# Add a DROP entry (TCP port) to a table, then remove it.
def test_poc_acl_entry_drop_create_remove(acl):
    """Add a DROP entry (one TCP destination port) to a table, then remove the entry."""
    table = acl.create_table(BASIC_FIELDS)
    status, entry = acl.add_entry(table, L1_PRIO, "SAI_PACKET_ACTION_DROP",
                                  [("L4_DST_PORT", L1_PORT, L1_PORT_MASK)])
    assert status == SUCCESS, f"entry create failed: {status}"
    status = acl.remove_entry(entry)
    assert status == SUCCESS, f"entry remove status: expected {SUCCESS!r}, got {status!r}"


# Set an entry priority and read it back; the values must match.
def test_poc_acl_entry_priority_readback(acl, npu):
    """Create an entry with a chosen priority and read the priority back from SAI."""
    table = acl.create_table(BASIC_FIELDS)
    status, entry = acl.add_entry(table, L1_PRIO_READBACK, "SAI_PACKET_ACTION_DROP",
                                  [("L4_DST_PORT", L1_PORT, L1_PORT_MASK)])
    assert status == SUCCESS, f"entry create failed: {status}"
    prio = read_attr(npu, entry, "SAI_ACL_ENTRY_ATTR_PRIORITY")
    assert prio == str(L1_PRIO_READBACK), f"priority readback: {prio}"


# Bind a table to a port and read it back, then unbind and read again.
def test_poc_acl_bind_port(acl, npu, poc_ports):
    """Bind an ACL table to a port, read the binding back, unbind, read again."""
    port = poc_ports[0]
    table = acl.create_table(BASIC_FIELDS)
    acl.bind_to_port(table, port)
    bound = read_attr(npu, port, PORT_ACL_ATTR, UNBOUND)
    assert bound == table, f"port ACL readback: {bound}"
    acl.unbind_port(port)
    after = read_attr(npu, port, PORT_ACL_ATTR, UNBOUND)
    assert after == UNBOUND, f"port's ingress ACL after unbind: expected {UNBOUND!r}, got {after!r}"


# An entry matching SRC_IPV6 must be accepted when the table enables it.
def test_poc_acl_match_src_ipv6(acl):
    """An entry matching SRC_IPV6 must be accepted when the table has SRC_IPV6 enabled."""
    table = acl.create_table(IPV6_FIELDS)
    v6 = _L1["src_ipv6"]
    status, entry = acl.add_entry(
        table, L1_PRIO, "SAI_PACKET_ACTION_DROP",
        [("SRC_IPV6", v6["value"], v6["mask"])])
    assert status == SUCCESS, f"SRC_IPV6 entry create failed: {status}"
    acl.remove_entry(entry)


# An entry matching DST_MAC must be accepted when the table enables it.
def test_poc_acl_match_dst_mac(acl):
    """An entry matching DST_MAC must be accepted when the table has DST_MAC enabled."""
    table = acl.create_table(MAC_FIELDS)
    mac = _L1["dst_mac"]
    status, entry = acl.add_entry(
        table, L1_PRIO, "SAI_PACKET_ACTION_DROP",
        [("DST_MAC", mac["value"], mac["mask"])])
    assert status == SUCCESS, f"DST_MAC entry create failed: {status}"
    acl.remove_entry(entry)


# Create a table group and member, then remove member, group, table.
def test_poc_acl_table_group_create_remove(npu, acl):
    """Verify ACL table-group and member creation and removal on the target."""

    table_oid = None
    group_oid = None
    cleanup_problems = []

    try:
        table_oid = acl.create_table(
            fields=BASIC_FIELDS,
            stage=_ACLP["stage"],
            bind_point=_ACLP["bind_point"],
        )
        assert bool(table_oid), "ACL table creation returned no OID"
        print(f"RESULT acl_table_created={table_oid}")

        group_oid = acl.create_group(
            table=table_oid,
            stage=_ACLP["stage"],
            bind_point=_ACLP["bind_point"],
            priority=_ACLP["group_member_priority"],
        )
        assert bool(group_oid), "ACL table-group creation returned no OID"
        print(f"RESULT acl_table_group_created={group_oid}")

        assert bool(acl.groups), "ACL helper did not record the created group"
        assert bool(acl.members), "ACL helper did not record the created group member"
        print(f"RESULT acl_table_group_member_created={acl.members[-1]}")

    finally:
        # The helper removes dependent objects before their parents.
        cleanup_problems = acl.cleanup()
        print(f"RESULT acl_group_cleanup_problems={cleanup_problems}")

    assert cleanup_problems == [], f"ACL table-group cleanup failed: {cleanup_problems}"
    print("RESULT acl_table_group_create_remove=PASS")




# A field the table did not enable should be rejected (known gap on some targets).
def test_poc_acl_entry_unknown_field_rejected(acl):
    """Check whether ACL fields are rejected when not enabled in the table."""

    candidates = [tuple(c) for c in _L1["unknown_field_candidates"]]

    empty_table = acl.create_table(
        fields=[],
        stage=_ACLP["stage"],
        bind_point=_ACLP["bind_point"],
    )

    accepted = []
    inconclusive = []

    try:
        for index, (field, value, mask) in enumerate(candidates):
            control_table = acl.create_table(
                fields=[field],
                stage=_ACLP["stage"],
                bind_point=_ACLP["bind_point"],
            )

            control_status, _ = acl.add_entry(
                control_table,
                _L1["unknown_field_control_priority_base"] + index,
                "SAI_PACKET_ACTION_DROP",
                [(field, value, mask)],
            )

            print(f"RESULT control_{field}={control_status}")

            if control_status != "SAI_STATUS_SUCCESS":
                inconclusive.append(field)
                continue

            status, _ = acl.add_entry(
                empty_table,
                _L1["unknown_field_experiment_priority_base"] + index,
                "SAI_PACKET_ACTION_DROP",
                [(field, value, mask)],
            )

            print(f"RESULT empty_table_{field}={status}")

            if status == "SAI_STATUS_SUCCESS":
                accepted.append(field)

        print(f"RESULT accepted_on_empty_table={accepted}")
        print(f"RESULT inconclusive_fields={inconclusive}")

        assert accepted == [], ("SAI accepted match fields on an ACL table with no match "
                                "fields enabled: " + ", ".join(accepted))

    finally:
        problems = acl.cleanup()
        assert problems == [], f"ACL cleanup failed: {problems}"


# ------------------------------- Level 2 tests -------------------------------
def step(name, needs=()):
    """Mark a step as done when it passes; SKIP it when a step it needs is missing."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            state = kwargs["st"]
            missing = [n for n in needs if n not in state.done]
            if missing:
                pytest.skip("needs step(s) that did not pass: " + ", ".join(missing))
            fn(*args, **kwargs)
            state.done.add(name)
        return wrapper
    return deco


def need_traffic(npu):
    if not npu.run_traffic:
        pytest.skip("traffic mode is off (npu.run_traffic is False): no dataplane ports")
    assert PTF_IMPORT_ERROR is None, f"ptf.testutils not importable: {PTF_IMPORT_ERROR}"


@pytest.fixture(scope="class")
def st(npu):
    """State shared by the steps of ONE test class (TestPocAclDrop,
    TestPocAclPermitPriority). Each class gets a fresh state and, at the end of the
    class, anything a failed step left behind is removed, so the switch is left as
    it was found and a failure in one class cannot break the next."""
    state = SimpleNamespace(acl=AclHelper(npu), done=set(), table=None, group=None,
                            entries=[], vlan=None, vlan_members=[],
                            default_removed=[], fdb=[], pvid_changed=[],
                            l2_ready=False, baseline_ok=None,
                            t1=None, t2=None, e1=[], e2=[])
    yield state
    problems = state.acl.cleanup() + l2_teardown(npu, state)
    assert not problems, f"cleanup left objects behind: {problems}"


@pytest.fixture
def l2_start(request, npu, st):
    """Builds the forwarding path (VLAN + FDB) and runs the no-ACL control check, once per test
    class. Request it in the FIRST step of a class (before any ACL exists). It is not a test, so
    nothing shows up as SKIPPED; with traffic mode off it does nothing.

    The control check sends every port in the class attribute BASELINE_PORTS (default: the
    drop-test pair); if one does not pass, later traffic results prove nothing: this fixture
    errors and the traffic steps are skipped. Undone by the `st` fixture."""
    if not npu.run_traffic or st.l2_ready:
        return
    dataplane = request.getfixturevalue("dataplane")
    l2_setup(npu, st)
    st.l2_ready = True
    ports = getattr(request.cls, "BASELINE_PORTS", (DROP_PORT, FWD_PORT))
    result = {p: arrives(dataplane, p) for p in ports}
    print(f"RESULT baseline forwarded={result}")
    st.baseline_ok = all(result.values())
    assert st.baseline_ok, f"control check failed: TCP does not pass the ports without an ACL: {result}"


@pytest.fixture
def l2_ready(npu, st):
    """For traffic steps: skip unless l2_start ran and its control check passed."""
    need_traffic(npu)
    if not st.baseline_ok:
        pytest.skip("L2 path / control check not available (l2_start did not pass)")


def bind_to_ingress(npu, st, acl_oid=None, idx=IN_IDX):
    """Bind `acl_oid` (default: the class's table, or a group holding it when BIND_MODE is
    "group") to switch port idx; returns the status. Same logic as the existing classes."""
    if acl_oid is None:
        acl_oid = st.table
        if BIND_MODE == "group":
            st.group = st.acl.create_group(st.table)
            acl_oid = st.group
    return st.acl.bind_to_port(acl_oid, npu.port_oids[idx])


class TestPocAclDrop:
    """ACL drop rule: ingress ACL on port IN_IDX with DROP TCP/80 (priority 200)
    and FORWARD TCP/81 (priority 100); TCP/80 must not come out of OUT_IDX,
    TCP/81 must. TCP/82 matches no entry: its result is printed and never fails.

    The steps are separate tests that share state, exactly like the experiment
    in poc_shubham/test_acl_drop_exp.py. That structure is kept on purpose: the
    same checks written as ONE test function passed every control-plane call but
    TCP/80 was still forwarded on saivpp after 5 s of probing (18 Oct, two runs),
    while the step version passes. The cause of the difference is not known.

    BIND_MODE (top of the file) chooses whether the ACL table or an ACL table group
    holding it is bound to the port; the experiment can use either through
    acl_exp_config.json, and the RESULT acl_bound line prints which one ran.
    """

    @pytest.fixture(autouse=True)
    def on_prev_test_failure(self):
        """Overrides the conftest fixture of the same name for THIS class only.
        The conftest version resets the npu after a failed test, which would wipe
        the ACL objects the steps share. The `st` fixture cleans up instead."""
        yield

    # Create the ACL table.
    @step("table")
    def test_poc_acl_drop_03_table_created(self, npu, st, l2_start):
        """Create the ACL table that will hold the drop and forward rules."""
        st.table = st.acl.create_table(BASIC_FIELDS)
        assert bool(st.table) and st.table != UNBOUND, f"ACL table create returned {st.table!r}"

    # Add the DROP (80) and FORWARD (81) entries.
    @step("entries", needs=["table"])
    def test_poc_acl_drop_04_entries_created(self, npu, st):
        """Add the two rules: DROP TCP/80 (priority 200), FORWARD TCP/81 (priority 100)."""
        status, drop_oid = st.acl.add_entry(
            st.table, DROP_PRIO, "SAI_PACKET_ACTION_DROP", tcp_match(DROP_PORT))
        assert status == OK, f"DROP entry create failed: {status}"
        status, fwd_oid = st.acl.add_entry(
            st.table, FWD_PRIO, "SAI_PACKET_ACTION_FORWARD", tcp_match(FWD_PORT))
        assert status == OK, f"FORWARD entry create failed: {status}"
        st.entries = [drop_oid, fwd_oid]

    # Bind the ACL to the ingress port.
    @step("bound", needs=["entries"])
    def test_poc_acl_drop_05_bound_to_ingress_port(self, npu, st):
        """Bind the ACL to the ingress port: from now on it filters what enters there."""
        acl_oid = st.table
        if BIND_MODE == "group":
            st.group = st.acl.create_group(st.table)
            acl_oid = st.group
        status = st.acl.bind_to_port(acl_oid, npu.port_oids[IN_IDX])
        assert status == OK, f"bind status: expected {OK!r}, got {status!r}"
        print(f"RESULT acl_bound mode={BIND_MODE} to_port_index={IN_IDX}")

    # TCP 80 must NOT come out of the egress port.
    @pytest.mark.traffic
    @step("drop_checked", needs=["bound"])
    def test_poc_acl_drop_06_drop_port_is_dropped(
            self, npu, dataplane, st, l2_ready):
        """TCP/80 matches the DROP rule: it must NOT come out of the egress port."""
        need_traffic(npu)
        got = arrives(dataplane, DROP_PORT)
        print(f"RESULT tcp{DROP_PORT}_dropped={not got}")
        assert not got, f"TCP/{DROP_PORT} still came out of the egress port: DROP had no effect"

    # TCP 81 must come out of the egress port.
    @pytest.mark.traffic
    @step("fwd_checked", needs=["bound"])
    def test_poc_acl_drop_07_fwd_port_is_forwarded(
            self, npu, dataplane, st, l2_ready):
        """TCP/81 matches the FORWARD rule: it must come out of the egress port."""
        need_traffic(npu)
        got = arrives(dataplane, FWD_PORT)
        print(f"RESULT tcp{FWD_PORT}_forwarded={got}")
        assert got, f"TCP/{FWD_PORT} did not arrive although a FORWARD entry exists"

    # TCP 82 matches no rule; result is printed, never judged.
    @pytest.mark.traffic
    @step("unmatched_checked", needs=["bound"])
    def test_poc_acl_drop_08_unmatched_port_informational(
            self, npu, dataplane, st, l2_ready):
        """TCP/82 matches no rule: SAI says forward, some targets drop (implicit deny). Info only."""
        need_traffic(npu)
        got = arrives(dataplane, OTHER_PORT)
        print(f"RESULT tcp{OTHER_PORT}_unmatched_forwarded={got} "
              "(info only; False = implicit deny)")

    # The port's ingress ACL must read back as our table.
    @step("readback", needs=["bound"])
    def test_poc_acl_drop_09_port_acl_readback(self, npu, st):
        """Read the port's ingress ACL attribute: it must be what we bound."""
        bound = read_attr(npu, npu.port_oids[IN_IDX], PORT_ACL_ATTR, UNBOUND)
        expected = st.group or st.table
        assert bound == expected, f"port ACL readback: {bound}, expected {expected}"

    # Unbind the ACL from the port.
    @step("unbound", needs=["bound"])
    def test_poc_acl_drop_10_unbound(self, npu, st):
        """Unbind the ACL from the port (cleanup; forwarding is re-checked in step 13)."""
        status = st.acl.unbind_port(npu.port_oids[IN_IDX])
        assert status == OK, f"unbind status: expected {OK!r}, got {status!r}"

    # Remove the ACL entries.
    @step("entries_removed", needs=["entries", "unbound"])
    def test_poc_acl_drop_11_entries_removed(self, npu, st):
        """Remove both ACL entries (they must go before their table)."""
        for oid in reversed(st.entries):
            status = st.acl.remove_entry(oid)
            assert status == OK, f"remove entry {oid}: expected {OK!r}, got {status!r}"
        st.entries = []
        assert st.acl.entries == [], f"entries left behind: {st.acl.entries}"

    # Remove the ACL table.
    @step("table_removed", needs=["table", "entries_removed"])
    def test_poc_acl_drop_12_table_removed(self, npu, st):
        """Remove the table group (if used) and the table."""
        if st.group:
            st.acl.remove_group()
            st.group = None
        status = st.acl.remove_table(st.table)
        assert status == OK, f"remove table status: expected {OK!r}, got {status!r}"
        st.table = None
        assert st.acl.tables == [], f"tables left behind: {st.acl.tables}"

    # With the ACL gone, TCP 80 must pass again.
    @pytest.mark.traffic
    @step("after_removal", needs=["table_removed"])
    def test_poc_acl_drop_13_forwarding_after_acl_removed(
            self, npu, dataplane, st, l2_ready):
        """With the ACL gone, TCP/80 and TCP/81 must be forwarded again."""
        need_traffic(npu)
        drop_ok = arrives(dataplane, DROP_PORT)
        fwd_ok = arrives(dataplane, FWD_PORT)
        print(f"RESULT after_acl_removal tcp{DROP_PORT}_forwarded={drop_ok} "
              f"tcp{FWD_PORT}_forwarded={fwd_ok}")
        assert drop_ok and fwd_ok, "L2 forwarding broke after the ACL was removed"

    # Remove VLAN/FDB and restore default VLAN and PVID.
    @step("l2_removed")
    def test_poc_acl_drop_14_l2_removed_and_defaults_restored(self, npu, st):
        """Undo the L2 setup: the switch is left as it was found."""
        if not st.l2_ready:
            pytest.skip("no L2 setup was made (traffic mode off or the control check did not run)")
        problems = l2_teardown(npu, st)
        assert problems == [], problems


class TestPocAclPermitPriority:
    """A higher-priority permit (FORWARD) overrides a lower-priority DROP.

    One ingress ACL table on port IN_IDX holds five entries (a bigger number
    means a higher priority in SAI):
      TCP/80  DROP    priority LOW_PRIO     TCP/80  FORWARD priority HIGH_PRIO
      TCP/81  DROP    priority LOW_PRIO     (no permit: control, drop must work)
      TCP/82  FORWARD priority LOW_PRIO     TCP/82  DROP    priority HIGH_PRIO

    TCP/80 must come out of OUT_IDX (permit wins). TCP/81 must NOT (the drop
    entries are live, so the TCP/80 result is not a pass by accident). TCP/82 is
    the mirror case; its result is printed and never fails the test.

    Same step-by-step structure and bind mode as TestPocAclDrop, for the same
    reason: that structure is the one proven on saivpp.
    """

    BASELINE_PORTS = (PRIO_PORT, CTRL_DROP_PORT, REVERSE_PORT)   # control check in l2_ready

    @pytest.fixture(autouse=True)
    def on_prev_test_failure(self):
        """Same override as in TestPocAclDrop: the `st` fixture cleans up."""
        yield

    # Create the ACL table.
    @step("table")
    def test_poc_acl_permit_priority_03_table_created(self, npu, st, l2_start):
        """Create the ACL table that will hold the five rules."""
        st.table = st.acl.create_table(BASIC_FIELDS)
        assert bool(st.table) and st.table != UNBOUND, f"ACL table create returned {st.table!r}"

    # Add the DROP and FORWARD entries with different priorities.
    @step("entries", needs=["table"])
    def test_poc_acl_permit_priority_04_entries_created(self, npu, st):
        """Add the five rules (bigger priority number = higher priority)."""
        wanted = [
            (LOW_PRIO, "SAI_PACKET_ACTION_DROP", PRIO_PORT),
            (HIGH_PRIO, "SAI_PACKET_ACTION_FORWARD", PRIO_PORT),
            (LOW_PRIO, "SAI_PACKET_ACTION_DROP", CTRL_DROP_PORT),
            (LOW_PRIO, "SAI_PACKET_ACTION_FORWARD", REVERSE_PORT),
            (HIGH_PRIO, "SAI_PACKET_ACTION_DROP", REVERSE_PORT),
        ]
        for prio, action, port in wanted:
            status, oid = st.acl.add_entry(st.table, prio, action, tcp_match(port))
            assert status == OK, f"{action} TCP/{port} prio {prio} create failed: {status}"
            st.entries.append(oid)

    # Bind the ACL to the ingress port.
    @step("bound", needs=["entries"])
    def test_poc_acl_permit_priority_05_bound_to_ingress_port(self, npu, st):
        """Bind the ACL to the ingress port."""
        acl_oid = st.table
        if BIND_MODE == "group":
            st.group = st.acl.create_group(st.table)
            acl_oid = st.group
        status = st.acl.bind_to_port(acl_oid, npu.port_oids[IN_IDX])
        assert status == OK, f"bind status: expected {OK!r}, got {status!r}"
        print(f"RESULT acl_bound mode={BIND_MODE} to_port_index={IN_IDX}")

    # FORWARD (higher number) beats DROP: the packet must arrive.
    @pytest.mark.traffic
    @step("permit_checked", needs=["bound"])
    def test_poc_acl_permit_priority_06_permit_overrides_drop(
            self, npu, dataplane, st, l2_ready):
        """TCP/80 has DROP (low) and FORWARD (high): the higher-priority permit must win."""
        need_traffic(npu)
        got = arrives(dataplane, PRIO_PORT)
        print(f"RESULT tcp{PRIO_PORT}_permit_wins={got}")
        assert got, (f"TCP/{PRIO_PORT} was dropped although a higher-priority "
                     "FORWARD entry exists")

    # Control: a port with only a DROP entry must be dropped.
    @pytest.mark.traffic
    @step("control_checked", needs=["bound"])
    def test_poc_acl_permit_priority_07_drop_without_permit_is_dropped(
            self, npu, dataplane, st, l2_ready):
        """TCP/81 has only a DROP: it must be dropped, which proves the DROP rules are live."""
        need_traffic(npu)
        got = arrives(dataplane, CTRL_DROP_PORT)
        print(f"RESULT tcp{CTRL_DROP_PORT}_dropped={not got}")
        assert not got, (f"TCP/{CTRL_DROP_PORT} still came out: the DROP entries do not "
                         "work in this table, so step 06 proves nothing")

    # Reverse case: higher-priority DROP beats FORWARD: must be dropped.
    @pytest.mark.traffic
    @step("reverse_checked", needs=["bound"])
    def test_poc_acl_permit_priority_08_reverse_case_informational(
            self, npu, dataplane, st, l2_ready):
        """TCP/82 has FORWARD (low) and DROP (high): drop should win. Informational."""
        need_traffic(npu)
        got = arrives(dataplane, REVERSE_PORT)
        print(f"RESULT tcp{REVERSE_PORT}_dropped={not got} "
              "(info only; True = higher-priority DROP beat the lower FORWARD)")

    # Both entry priorities must read back as set.
    @step("readback", needs=["entries"])
    def test_poc_acl_permit_priority_09_priorities_read_back(self, npu, st):
        """Read the priorities of the TCP/80 DROP and FORWARD entries back from SAI."""
        low = read_attr(npu, st.entries[0], "SAI_ACL_ENTRY_ATTR_PRIORITY")
        high = read_attr(npu, st.entries[1], "SAI_ACL_ENTRY_ATTR_PRIORITY")
        assert (low, high) == (str(LOW_PRIO), str(HIGH_PRIO)), (
            f"priority readback: drop={low}, permit={high}")

    # Unbind the ACL from the port.
    @step("unbound", needs=["bound"])
    def test_poc_acl_permit_priority_10_unbound(self, npu, st):
        """Unbind the ACL from the port."""
        status = st.acl.unbind_port(npu.port_oids[IN_IDX])
        assert status == OK, f"unbind status: expected {OK!r}, got {status!r}"

    # Remove the ACL entries.
    @step("entries_removed", needs=["entries", "unbound"])
    def test_poc_acl_permit_priority_11_entries_removed(self, npu, st):
        """Remove the five entries (they must go before their table)."""
        for oid in reversed(st.entries):
            status = st.acl.remove_entry(oid)
            assert status == OK, f"remove entry {oid}: expected {OK!r}, got {status!r}"
        st.entries = []
        assert st.acl.entries == [], f"entries left behind: {st.acl.entries}"

    # Remove the ACL table.
    @step("table_removed", needs=["table", "entries_removed"])
    def test_poc_acl_permit_priority_12_table_removed(self, npu, st):
        """Remove the table group (if used) and the table."""
        if st.group:
            st.acl.remove_group()
            st.group = None
        status = st.acl.remove_table(st.table)
        assert status == OK, f"remove table status: expected {OK!r}, got {status!r}"
        st.table = None
        assert st.acl.tables == [], f"tables left behind: {st.acl.tables}"

    # With the ACL gone, all test ports must pass again.
    @pytest.mark.traffic
    @step("after_removal", needs=["table_removed"])
    def test_poc_acl_permit_priority_13_forwarding_after_acl_removed(
            self, npu, dataplane, st, l2_ready):
        """With the ACL gone, all three TCP ports must be forwarded again."""
        need_traffic(npu)
        result = {p: arrives(dataplane, p)
                  for p in (PRIO_PORT, CTRL_DROP_PORT, REVERSE_PORT)}
        print(f"RESULT after_acl_removal forwarded={result}")
        assert all(result.values()), f"L2 forwarding broke after the ACL was removed: {result}"

    # Remove VLAN/FDB and restore default VLAN and PVID.
    @step("l2_removed")
    def test_poc_acl_permit_priority_14_l2_removed_and_defaults_restored(self, npu, st):
        """Undo the L2 setup: the switch is left as it was found."""
        if not st.l2_ready:
            pytest.skip("no L2 setup was made (traffic mode off or the control check did not run)")
        problems = l2_teardown(npu, st)
        assert problems == [], problems


# ------------------------- Mentor scenarios (Level 2 + negatives) -------------------------
def _winner(entries):
    """Action of the entry with the biggest priority number (SAI: bigger number wins)."""
    return max(entries, key=lambda e: e[1])[0]


def _destroy_acl(st, npu):
    """Final step of a class: unbind, remove entries, group members, groups, tables."""
    problems = st.acl.cleanup()
    st.table = st.group = st.t1 = st.t2 = None
    st.entries, st.e1, st.e2 = [], [], []
    assert problems == [], f"ACL cleanup left objects behind: {problems}"


# One test per action: the report shows one line for each of DROP, FORWARD and EMPTY.
@pytest.mark.traffic
@pytest.mark.parametrize("action", ["DROP", "FORWARD", "EMPTY"])
def test_poc_acl_single_action(npu, dataplane, acl, action):
    """One ACL table on the ingress port. DROP and FORWARD: one entry per listed TCP port, all
    with that action. EMPTY: the table has no entry at all.

    Asserted: every listed port arrives for FORWARD and EMPTY (an empty table matches nothing)
    and does not arrive for DROP; after the ACL is removed every listed port arrives again.
    Info only: the unlisted TCP port (no entry in any case)."""
    need_traffic(npu)
    ports = tuple(_ALLP["ports"])
    unlisted = _ALLP["unlisted_port"]
    expect_arrives = action != "DROP"
    st = SimpleNamespace(acl=acl, table=None, group=None, entries=[], vlan=None, vlan_members=[],
                         default_removed=[], fdb=[], pvid_changed=[])
    try:
        l2_setup(npu, st)
        control = {p: arrives(dataplane, p) for p in ports + (unlisted,)}
        print(f"RESULT control_no_acl={control}")
        assert all(control.values()), f"control check failed: TCP does not pass without an ACL: {control}"

        st.table = acl.create_table(BASIC_FIELDS)
        assert bool(st.table) and st.table != UNBOUND, f"ACL table create returned {st.table!r}"
        if action != "EMPTY":
            for port in ports:
                status, oid = acl.add_entry(st.table, _ALLP["entry_priority"],
                                            ACTION_PREFIX + action, tcp_match(port))
                assert status == OK, f"{action} TCP/{port} create failed: {status}"
                st.entries.append(oid)
        status = bind_to_ingress(npu, st)
        assert status == OK, f"bind status: expected {OK!r}, got {status!r}"

        got = {p: arrives(dataplane, p) for p in ports}
        got_unlisted = arrives(dataplane, unlisted)
        print(f"RESULT {action.lower()} arrived={got} tcp{unlisted}_arrived={got_unlisted} (info only)")
        wrong = [p for p, g in got.items() if g != expect_arrives]
        assert not wrong, (f"{action}: arrived must be {expect_arrives} for TCP {list(ports)}; "
                           f"these differ: {wrong}")

        problems = acl.cleanup()
        assert problems == [], f"ACL cleanup failed: {problems}"
        after = {p: arrives(dataplane, p) for p in ports}
        assert all(after.values()), f"forwarding broke after the ACL was removed: {after}"
    finally:
        problems = acl.cleanup() + l2_teardown(npu, st)
        assert problems == [], f"cleanup left objects behind: {problems}"


def _hier_expect(entries):
    """entries: [(tcp_port, action, priority)] of all tables. Returns (sorted ports,
    {port: True if the highest priority entry for that port is FORWARD})."""
    ports = sorted({e[0] for e in entries})
    return ports, {p: _winner([(a, pr) for q, a, pr in entries if q == p]) == "FORWARD" for p in ports}


class TestPocAclHierarchy:
    """port > ACL table group > 2 ACL tables > entries (action, priority); one test per step.

    T1: five mixed DROP/FORWARD entries on TCP/80 and TCP/81; T2: the same on TCP/82 and TCP/83
    (ACL.json scenarios.hierarchy). Both tables are members of ONE group. Per TCP port the highest
    priority number wins. forward = enter port 0, leave port 1; reverse = enter port 1, leave port 0.

    Asserted: with the group not bound nothing is filtered; bound to port 0 only forward is
    filtered; bound to port 1 as well both directions are filtered; after unbinding the group and
    removing the ACL objects every port passes in both directions again. A failed step makes the
    steps that need it SKIP; the last step always clears everything."""

    T1_ENTRIES, T2_ENTRIES = _HIER["t1_entries"], _HIER["t2_entries"]
    PORTS, EXPECT = _hier_expect(T1_ENTRIES + T2_ENTRIES)   # EXPECT: True = the packet must arrive
    BASELINE_PORTS = tuple(PORTS)               # control check of l2_start
    ALLPASS = dict.fromkeys(PORTS, True)

    @classmethod
    def _check(cls, dataplane, label, want_fwd, want_rev):
        fwd = {p: arrives(dataplane, p) for p in cls.PORTS}
        rev = {p: arrives(dataplane, p, reverse=True) for p in cls.PORTS}
        print(f"RESULT {label} forward={fwd} reverse={rev}")
        assert fwd == want_fwd, f"{label}: forward arrived={fwd}, expected {want_fwd}"
        assert rev == want_rev, f"{label}: reverse arrived={rev}, expected {want_rev}"

    @step("tables")
    def test_poc_acl_hierarchy_01_create_two_tables(self, npu, st, l2_start):
        """Step 1: create table 1 and table 2 (same match fields)."""
        st.t1, st.t2 = st.acl.create_table(BASIC_FIELDS), st.acl.create_table(BASIC_FIELDS)
        assert st.t1 != st.t2 and UNBOUND not in (st.t1, st.t2), f"table oids: {st.t1}, {st.t2}"

    @step("entries", needs=["tables"])
    def test_poc_acl_hierarchy_02_create_entries(self, npu, st):
        """Step 2: five mixed DROP/FORWARD entries in each table (T1: TCP/80, 81; T2: TCP/82, 83)."""
        assert len(self.T1_ENTRIES) >= 5 and len(self.T2_ENTRIES) >= 5, \
            "ACL.json: each table needs at least 5 entries"
        for table, entries in ((st.t1, self.T1_ENTRIES), (st.t2, self.T2_ENTRIES)):
            for port, action, prio in entries:
                status, _ = st.acl.add_entry(table, prio, ACTION_PREFIX + action, tcp_match(port))
                assert status == OK, f"{action} TCP/{port} prio {prio} create failed: {status}"
        print(f"RESULT entries table1={len(self.T1_ENTRIES)} table2={len(self.T2_ENTRIES)} "
              f"expected_arrive={self.EXPECT}")

    @step("group", needs=["entries"])
    def test_poc_acl_hierarchy_03_create_group_with_both_tables(self, npu, st):
        """Step 3: one table group with both tables as members."""
        st.group = st.acl.create_group(st.t1, priority=_HIER["member_priority_t1"])
        member = st.acl.add_group_member(st.group, st.t2, _HIER["member_priority_t2"])
        assert bool(member) and member != UNBOUND, f"group member create returned {member!r}"
        assert len(st.acl.members) == 2, f"group members: {st.acl.members}"

    @pytest.mark.traffic
    @step("unbound_checked", needs=["group"])
    def test_poc_acl_hierarchy_04_traffic_group_not_bound(self, npu, dataplane, st, l2_ready):
        """Step 4: group not bound to any port: every port passes forward and reverse."""
        self._check(dataplane, "group_not_bound", self.ALLPASS, self.ALLPASS)

    @pytest.mark.traffic
    @step("bound_port0", needs=["unbound_checked"])
    def test_poc_acl_hierarchy_05_bind_port0_traffic_both_ways(self, npu, dataplane, st, l2_ready):
        """Step 5: bind the group to port 0: forward follows the ACL, reverse (enters port 1) passes."""
        status = st.acl.bind_to_port(st.group, npu.port_oids[IN_IDX])
        assert status == OK, f"bind port {IN_IDX} status: expected {OK!r}, got {status!r}"
        self._check(dataplane, "bound_port0", self.EXPECT, self.ALLPASS)

    @pytest.mark.traffic
    @step("bound_port1", needs=["bound_port0"])
    def test_poc_acl_hierarchy_06_bind_port1_traffic_both_ways(self, npu, dataplane, st, l2_ready):
        """Step 6: bind the group to port 1 as well (port 0 stays bound): both directions follow the ACL."""
        status = st.acl.bind_to_port(st.group, npu.port_oids[OUT_IDX])
        assert status == OK, f"bind port {OUT_IDX} status: expected {OK!r}, got {status!r}"
        self._check(dataplane, "bound_port0_and_port1", self.EXPECT, self.EXPECT)

    @step("removed", needs=["bound_port1"])
    def test_poc_acl_hierarchy_07_unbind_group_and_remove_acl(self, npu, st):
        """Step 7: unbind the group from both ports, remove entries, group members, group and tables."""
        for idx in (IN_IDX, OUT_IDX):
            status = st.acl.unbind_port(npu.port_oids[idx])
            assert status == OK, f"unbind port {idx} status: expected {OK!r}, got {status!r}"
            got = read_attr(npu, npu.port_oids[idx], PORT_ACL_ATTR, UNBOUND)
            assert got == UNBOUND, f"port {idx} ACL after unbind: {got}, expected {UNBOUND}"
        _destroy_acl(st, npu)

    @pytest.mark.traffic
    @step("after_removal", needs=["removed"])
    def test_poc_acl_hierarchy_08_traffic_after_unbind(self, npu, dataplane, st, l2_ready):
        """Step 8: ACL unbound and removed: every port passes forward and reverse."""
        self._check(dataplane, "after_removal", self.ALLPASS, self.ALLPASS)

    @step("cleared")
    def test_poc_acl_hierarchy_09_clear_all(self, npu, st):
        """Step 9 (teardown): remove anything still left (ACL objects, VLAN, FDB, PVIDs). Always runs."""
        problems = st.acl.cleanup()
        if st.l2_ready:
            problems += l2_teardown(npu, st)
        assert problems == [], f"cleanup left objects behind: {problems}"


class TestPocAclTwoTableGroup:
    """Two ACL tables, one entry each on the same TCP port, both tables in ONE group bound to a port.

    T1 and T2 each hold one entry for TCP/<port> with different actions and priorities
    (ACL.json scenarios.two_table_group). In a PARALLEL group a conflict between tables is resolved
    by the TABLE (group member) priority, not the entry priority (saiacl.h); the bigger member
    priority number is taken to win, as for entries. The entry priorities are chosen to point the
    other way, so a target that compares entry priorities fails here.

    Asserted: with the group bound the listed port follows the winning entry and the control port
    (no entry) passes; after unbind and removal both ports pass again. A failed step makes the
    steps that need it SKIP; the last step always clears everything."""

    PORT, CONTROL = _TTG["port"], _TTG["control_port"]
    T1_ENTRY, T2_ENTRY = _TTG["t1_entry"], _TTG["t2_entry"]
    WINNER = _winner([(T1_ENTRY[0], int(_TTG["member_priority_t1"])),
                      (T2_ENTRY[0], int(_TTG["member_priority_t2"]))])
    BASELINE_PORTS = (PORT, CONTROL)            # control check of l2_start

    @pytest.fixture(autouse=True)
    def on_prev_test_failure(self):
        """Overrides the conftest fixture for THIS class only; the `st` fixture cleans up instead."""
        yield

    @step("tables")
    def test_poc_acl_two_table_group_01_create_two_tables(self, npu, st, l2_start):
        """Step 1: create table 1 and table 2 (same match fields)."""
        st.t1, st.t2 = st.acl.create_table(BASIC_FIELDS), st.acl.create_table(BASIC_FIELDS)
        assert st.t1 != st.t2 and UNBOUND not in (st.t1, st.t2), f"table oids: {st.t1}, {st.t2}"

    @step("entries", needs=["tables"])
    def test_poc_acl_two_table_group_02_create_entries(self, npu, st):
        """Step 2: one entry per table, both on the same TCP port, different actions and priorities."""
        for table, (action, prio) in ((st.t1, self.T1_ENTRY), (st.t2, self.T2_ENTRY)):
            status, _ = st.acl.add_entry(table, prio, ACTION_PREFIX + action, tcp_match(self.PORT))
            assert status == OK, f"{action} TCP/{self.PORT} prio {prio} create failed: {status}"
        print(f"RESULT entries port={self.PORT} t1={self.T1_ENTRY} t2={self.T2_ENTRY} winner={self.WINNER}")

    @step("group", needs=["entries"])
    def test_poc_acl_two_table_group_03_create_group_with_both_tables(self, npu, st):
        """Step 3: one table group with both tables as members."""
        st.group = st.acl.create_group(st.t1, priority=_TTG["member_priority_t1"])
        member = st.acl.add_group_member(st.group, st.t2, _TTG["member_priority_t2"])
        assert bool(member) and member != UNBOUND, f"group member create returned {member!r}"
        assert len(st.acl.members) == 2, f"group members: {st.acl.members}"

    @step("bound", needs=["group"])
    def test_poc_acl_two_table_group_04_bind_group_to_port(self, npu, st):
        """Step 4: bind the group to the ingress port and read the binding back."""
        status = st.acl.bind_to_port(st.group, npu.port_oids[IN_IDX])
        assert status == OK, f"bind port {IN_IDX} status: expected {OK!r}, got {status!r}"
        got = read_attr(npu, npu.port_oids[IN_IDX], PORT_ACL_ATTR, UNBOUND)
        assert got == st.group, f"port {IN_IDX} ACL readback: {got}, expected {st.group}"

    @pytest.mark.traffic
    @step("traffic", needs=["bound"])
    def test_poc_acl_two_table_group_05_traffic_follows_winning_entry(self, npu, dataplane, st, l2_ready):
        """Step 5: send TCP/<port> and the control port: <port> follows the winning entry, control passes."""
        got = {p: arrives(dataplane, p) for p in (self.PORT, self.CONTROL)}
        expect = {self.PORT: self.WINNER == "FORWARD", self.CONTROL: True}
        print(f"RESULT two_table_group arrived={got} expected={expect}")
        assert got == expect, f"arrived={got}, expected {expect}"

    @step("removed", needs=["bound"])
    def test_poc_acl_two_table_group_06_unbind_and_remove_acl(self, npu, st):
        """Step 6: unbind the group, remove entries, group members, group and tables."""
        status = st.acl.unbind_port(npu.port_oids[IN_IDX])
        assert status == OK, f"unbind port {IN_IDX} status: expected {OK!r}, got {status!r}"
        got = read_attr(npu, npu.port_oids[IN_IDX], PORT_ACL_ATTR, UNBOUND)
        assert got == UNBOUND, f"port {IN_IDX} ACL after unbind: {got}, expected {UNBOUND}"
        _destroy_acl(st, npu)

    @pytest.mark.traffic
    @step("after_removal", needs=["removed"])
    def test_poc_acl_two_table_group_07_traffic_after_removal(self, npu, dataplane, st, l2_ready):
        """Step 7: ACL unbound and removed: both ports pass again."""
        got = {p: arrives(dataplane, p) for p in (self.PORT, self.CONTROL)}
        print(f"RESULT after_removal arrived={got}")
        assert all(got.values()), f"forwarding broke after the ACL was removed: {got}"

    @step("cleared")
    def test_poc_acl_two_table_group_08_clear_all(self, npu, st):
        """Step 8 (teardown): remove anything still left (ACL objects, VLAN, FDB, PVIDs). Always runs."""
        problems = st.acl.cleanup()
        if st.l2_ready:
            problems += l2_teardown(npu, st)
        assert problems == [], f"cleanup left objects behind: {problems}"


class TestPocAclTwoTableMixed:
    """Two ACL tables, each with a DROP and a FORWARD entry on the same TCP port, both tables in ONE
    group bound to a port (ACL.json scenarios.two_table_mixed).

    Inside a table the bigger entry priority number wins; between the tables of a PARALLEL group the
    bigger member priority number is taken to win, as in TestPocAclTwoTableGroup. The expected
    result is computed from the JSON values, not hard-coded.

    Asserted: with the group bound the listed port follows the winning entry of the winning table and
    the control port (no entry) passes; after unbind and removal both ports pass again. A failed step
    makes the steps that need it SKIP; the last step always clears everything."""

    PORT, CONTROL = _TTM["port"], _TTM["control_port"]
    T1_ENTRIES, T2_ENTRIES = _TTM["t1_entries"], _TTM["t2_entries"]
    MEMBER_T1, MEMBER_T2 = _TTM["member_priority_t1"], _TTM["member_priority_t2"]
    T1_WIN = _winner([(a, int(p)) for a, p in T1_ENTRIES])
    T2_WIN = _winner([(a, int(p)) for a, p in T2_ENTRIES])
    WINNER = _winner([(T1_WIN, int(MEMBER_T1)), (T2_WIN, int(MEMBER_T2))])
    BASELINE_PORTS = (PORT, CONTROL)            # control check of l2_start

    @pytest.fixture(autouse=True)
    def on_prev_test_failure(self):
        """Overrides the conftest fixture for THIS class only; the `st` fixture cleans up instead."""
        yield

    @step("tables")
    def test_poc_acl_two_table_mixed_01_create_two_tables(self, npu, st, l2_start):
        """Step 1: create table 1 and table 2 (same match fields)."""
        st.t1, st.t2 = st.acl.create_table(BASIC_FIELDS), st.acl.create_table(BASIC_FIELDS)
        assert st.t1 != st.t2 and UNBOUND not in (st.t1, st.t2), f"table oids: {st.t1}, {st.t2}"

    @step("entries", needs=["tables"])
    def test_poc_acl_two_table_mixed_02_create_entries(self, npu, st):
        """Step 2: a DROP and a FORWARD entry in each table, all on the same TCP port."""
        for table, entries in ((st.t1, self.T1_ENTRIES), (st.t2, self.T2_ENTRIES)):
            for action, prio in entries:
                status, oid = st.acl.add_entry(table, prio, ACTION_PREFIX + action, tcp_match(self.PORT))
                assert status == OK, f"{action} TCP/{self.PORT} prio {prio} create failed: {status}"
                (st.e1 if table == st.t1 else st.e2).append((action, int(prio), oid))
        print(f"RESULT entries port={self.PORT} t1={self.T1_ENTRIES} t2={self.T2_ENTRIES} "
              f"t1_winner={self.T1_WIN} t2_winner={self.T2_WIN} winner={self.WINNER}")

    @step("group", needs=["entries"])
    def test_poc_acl_two_table_mixed_03_create_group_with_both_tables(self, npu, st):
        """Step 3: one table group with both tables as members."""
        st.group = st.acl.create_group(st.t1, priority=self.MEMBER_T1)
        member = st.acl.add_group_member(st.group, st.t2, self.MEMBER_T2)
        assert bool(member) and member != UNBOUND, f"group member create returned {member!r}"
        assert len(st.acl.members) == 2, f"group members: {st.acl.members}"

    @step("bound", needs=["group"])
    def test_poc_acl_two_table_mixed_04_bind_group_to_port(self, npu, st):
        """Step 4: bind the group to the ingress port and read the binding back."""
        status = st.acl.bind_to_port(st.group, npu.port_oids[IN_IDX])
        assert status == OK, f"bind port {IN_IDX} status: expected {OK!r}, got {status!r}"
        got = read_attr(npu, npu.port_oids[IN_IDX], PORT_ACL_ATTR, UNBOUND)
        assert got == st.group, f"port {IN_IDX} ACL readback: {got}, expected {st.group}"

    @pytest.mark.traffic
    @step("traffic", needs=["bound"])
    def test_poc_acl_two_table_mixed_05a_traffic_forward(self, npu, dataplane, st, l2_ready):
        """Step 5a (FORWARD case): send TCP/<port> and the control port: <port> follows the winning
        entry of the winning table (FORWARD with the ACL.json values), control passes."""
        got = {p: arrives(dataplane, p) for p in (self.PORT, self.CONTROL)}
        expect = {self.PORT: self.WINNER == "FORWARD", self.CONTROL: True}
        print(f"RESULT two_table_mixed_5a arrived={got} expected={expect}")
        assert got == expect, f"arrived={got}, expected {expect}"

    @pytest.mark.traffic
    @step("traffic_drop", needs=["traffic"])
    def test_poc_acl_two_table_mixed_05b_traffic_drop(self, npu, dataplane, st, l2_ready):
        """Step 5b (DROP case): remove the FORWARD entry of the winning table (the table with the
        bigger member priority). Its remaining DROP entry now wins inside that table and the table
        still wins across tables, so <port> must be dropped; control passes. Expectation is computed
        from the entries left."""
        win_entries, win_name = ((st.e2, "t2") if int(self.MEMBER_T2) > int(self.MEMBER_T1)
                                 else (st.e1, "t1"))
        fwd = [e for e in win_entries if e[0] == "FORWARD"]
        assert fwd, f"{win_name} has no FORWARD entry to remove"
        for entry in fwd:
            status = st.acl.remove_entry(entry[2])
            assert status == OK, f"remove {win_name} FORWARD prio {entry[1]} failed: {status}"
            win_entries.remove(entry)
        t1_win = _winner([(a, p) for a, p, _ in st.e1])
        t2_win = _winner([(a, p) for a, p, _ in st.e2])
        winner = _winner([(t1_win, int(self.MEMBER_T1)), (t2_win, int(self.MEMBER_T2))])
        got = {p: arrives(dataplane, p) for p in (self.PORT, self.CONTROL)}
        expect = {self.PORT: winner == "FORWARD", self.CONTROL: True}
        print(f"RESULT two_table_mixed_5b removed={win_name}_FORWARD winner={winner} "
              f"arrived={got} expected={expect}")
        assert winner == "DROP", f"scenario does not select DROP: winner={winner}"
        assert got == expect, f"arrived={got}, expected {expect}"

    @step("removed", needs=["bound"])
    def test_poc_acl_two_table_mixed_06_unbind_and_remove_acl(self, npu, st):
        """Step 6: unbind the group, remove entries, group members, group and tables."""
        status = st.acl.unbind_port(npu.port_oids[IN_IDX])
        assert status == OK, f"unbind port {IN_IDX} status: expected {OK!r}, got {status!r}"
        got = read_attr(npu, npu.port_oids[IN_IDX], PORT_ACL_ATTR, UNBOUND)
        assert got == UNBOUND, f"port {IN_IDX} ACL after unbind: {got}, expected {UNBOUND}"
        _destroy_acl(st, npu)

    @pytest.mark.traffic
    @step("after_removal", needs=["removed"])
    def test_poc_acl_two_table_mixed_07_traffic_after_removal(self, npu, dataplane, st, l2_ready):
        """Step 7: ACL unbound and removed: both ports pass again."""
        got = {p: arrives(dataplane, p) for p in (self.PORT, self.CONTROL)}
        print(f"RESULT after_removal arrived={got}")
        assert all(got.values()), f"forwarding broke after the ACL was removed: {got}"

    @step("cleared")
    def test_poc_acl_two_table_mixed_08_clear_all(self, npu, st):
        """Step 8 (teardown): remove anything still left (ACL objects, VLAN, FDB, PVIDs). Always runs."""
        problems = st.acl.cleanup()
        if st.l2_ready:
            problems += l2_teardown(npu, st)
        assert problems == [], f"cleanup left objects behind: {problems}"


# Negative traffic tests: each one shows that an ACL does NOT act where the docs say it must not.
NEG_DROP, NEG_OTHER = _NEG["drop_port"], _NEG["other_port"]


def _neg_run(npu, dataplane, acl, entries, bind, ports):
    """Negative scenario runner. entries: [(tcp_port, action, admin_state)] in ONE table;
    bind: bind that table to the ingress port. Control first (no ACL: every port in `ports`
    must pass), then the scenario. Returns {tcp_port: arrived}. Everything is removed at the end."""
    st = SimpleNamespace(acl=acl, table=None, group=None, entries=[], vlan=None, vlan_members=[],
                         default_removed=[], fdb=[], pvid_changed=[])
    try:
        l2_setup(npu, st)
        control = {p: arrives(dataplane, p) for p in ports}
        print(f"RESULT neg_control_no_acl={control}")
        assert all(control.values()), f"control check failed: TCP does not pass without an ACL: {control}"

        if entries:
            st.table = acl.create_table(BASIC_FIELDS)
            assert bool(st.table) and st.table != UNBOUND, f"ACL table create returned {st.table!r}"
            for port, action, admin in entries:
                status, oid = acl.add_entry(st.table, _NEG["drop_priority"], ACTION_PREFIX + action,
                                            tcp_match(port), admin_state=admin)
                assert status == OK, f"{action} TCP/{port} (admin {admin}) create failed: {status}"
        if bind:
            status = bind_to_ingress(npu, st)
            assert status == OK, f"bind status: expected {OK!r}, got {status!r}"

        result = {p: arrives(dataplane, p) for p in ports}
        print(f"RESULT neg_arrived={result}")
        return result
    finally:
        problems = acl.cleanup() + l2_teardown(npu, st)
        assert problems == [], f"cleanup left objects behind: {problems}"


@pytest.mark.traffic
def test_poc_acl_neg_drop_packet_not_received(npu, dataplane, acl):
    """DROP entry on TCP/drop_port, table bound to the ingress port: that packet must NOT come out."""
    need_traffic(npu)
    got = _neg_run(npu, dataplane, acl, [(NEG_DROP, "DROP", "true")], bind=True, ports=(NEG_DROP,))
    assert got[NEG_DROP] is False, f"TCP/{NEG_DROP} matched a DROP entry but still arrived"


@pytest.mark.traffic
def test_poc_acl_neg_unbound_drop_table_does_not_filter(npu, dataplane, acl):
    """Same DROP entry, but the table is NOT bound to any port: TCP/drop_port must still arrive."""
    need_traffic(npu)
    got = _neg_run(npu, dataplane, acl, [(NEG_DROP, "DROP", "true")], bind=False, ports=(NEG_DROP,))
    assert got[NEG_DROP] is True, f"TCP/{NEG_DROP} was dropped by a table that is not bound to any port"


@pytest.mark.traffic
def test_poc_acl_neg_unmatched_port_not_dropped(npu, dataplane, acl):
    """DROP entry on TCP/drop_port only: a packet on TCP/other_port matches nothing and must arrive."""
    need_traffic(npu)
    got = _neg_run(npu, dataplane, acl, [(NEG_DROP, "DROP", "true")], bind=True, ports=(NEG_DROP, NEG_OTHER))
    assert got[NEG_OTHER] is True, f"TCP/{NEG_OTHER} has no entry but did not arrive: {got}"


# --------------------------- Negative tests (control plane) ---------------------------
def test_poc_acl_neg_entry_on_removed_table_rejected(npu, acl):
    """An entry cannot be created in a table that no longer exists."""
    table = acl.create_table(BASIC_FIELDS)
    assert acl.remove_table(table) == OK
    try:
        status, _ = acl.add_entry(table, _NEG["drop_priority"], ACTION_PREFIX + "DROP",
                                  tcp_match(_NEG["drop_port"]))
    except Exception as exc:                  # noqa: BLE001
        # No status came back: that is not a refusal. Reset so the next test starts clean.
        npu.reset()
        pytest.fail(f"target returned no status for an entry in a removed table: {exc}")
    print(f"RESULT entry_on_removed_table status={status}")
    assert status != OK, "SAI created an ACL entry in a removed table"
