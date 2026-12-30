"""Shared pytest setup for tests/poc (mounted in the containers as tests/poc_<name>).

All target-specific information comes from tests/poc/targets/<profile>.json.
run_poc.sh selects the profile (env POC_TARGET_PROFILE, or --target-profile).
"""
import fnmatch
import json
import os
import re
import time
from pathlib import Path

import pytest

if __package__:
    # Before lib is imported, so helper asserts report their values too (test log and failures).
    pytest.register_assert_rewrite(f"{__package__}.lib")

from .lib import l2, testlog

HERE = Path(__file__).resolve().parent
TARGETS = HERE / "targets"
REPORTS = HERE / "reports"
DEFAULT_PORTS = list(range(8))
PCAP_IFACES = ["veth1", "veth2", "veth3"]  # PTF ports 0-2 (see the testbed file)
PROFILE = pytest.StashKey[dict]()
GAP = pytest.StashKey[str]()            # reason, on tests the profile lists in expected_gaps
GAP_AS_XFAIL = ("acl", "counters")      # markers whose gaps are reported as xfailed, not passed

MARKERS = (
    ("l2", "Track A: L2 forwarding and VLANs"),
    ("l3", "Track B: L3 unicast routing"),
    ("acl", "Track C: ACL"),
    ("counters", "Track C: port counters"),
    ("traffic", "needs --traffic and a forwarding target"),
    ("negative", "bad input must be rejected"),
)


def pytest_addoption(parser):
    parser.addoption(
        "--target-profile",
        default=os.environ.get("POC_TARGET_PROFILE", ""),
        help="profile name in tests/poc/targets/ (run_poc.sh sets it)",
    )
    parser.addoption(
        "--mld-filter",
        choices=("auto", "on", "off"),
        default="auto",
        help="auto: follow the profile's traffic_filters; on/off: override (verification runs)",
    )


def pytest_configure(config):
    for name, text in MARKERS:
        config.addinivalue_line("markers", f"{name}: {text}")
    name = config.getoption("--target-profile")
    profile = {}
    if name:
        path = TARGETS / f"{name}.json"
        if not path.is_file():
            raise pytest.UsageError(f"target profile not found: {path}")
        profile = json.loads(path.read_text())
    config.stash[PROFILE] = profile
    # Per-test log of real events (lib/testlog.py); written next to the --junitxml report.
    testlog.configure(
        config,
        header={"profile": name or None, "mld": _mld_wanted(config),
                "gaps": len(profile.get("expected_gaps", {})),
                "ports": profile.get("ports", DEFAULT_PORTS), "filters": profile.get("traffic_filters", [])},
        is_mld=l2.is_mld,
    )


def _mld_wanted(config):
    mode = config.getoption("--mld-filter")
    if mode != "auto":
        return mode == "on"
    return "mld" in config.stash[PROFILE].get("traffic_filters", [])


def pytest_report_header(config):
    name = config.getoption("--target-profile") or "(none)"
    return f"poc target profile: {name} | mld filter: {'on' if _mld_wanted(config) else 'off'}"


def pytest_report_teststatus(report, config):
    """Show expected failures (gaps) as PASSED in the terminal."""
    if report.when == "call" and report.skipped and hasattr(report, "wasxfail"):
        return "passed", ".", "PASSED"


def pytest_collection_modifyitems(config, items):
    """Remember, on every test named in the profile's expected_gaps, why it is a known gap.

    A known gap is NOT an xfail any more: the test runs normally, and pytest_runtest_makereport
    (below) reports it as PASSED when it fails as the profile predicts (as xfailed for the
    markers in GAP_AS_XFAIL; the terminal prints PASSED for both). If it starts to pass,
    the gap is closed and the test is reported FAILED, so the profile entry gets removed (the
    same strictness the old strict xfail had)."""
    gaps = config.stash[PROFILE].get("expected_gaps", {})
    for item in items:
        for pattern, reason in gaps.items():
            # '[' is literal (parametrized ids like name[4095]); '*' and '?' stay wildcards
            if fnmatch.fnmatchcase(item.name, pattern.replace("[", "[[]")):
                item.stash[GAP] = reason
                break


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    gap = item.stash.get(GAP, None)
    # A test may prove at run time that it hit a known target defect (see
    # test_poc_counters_delta): it adds ("dynamic_gap", reason) to user_properties.
    # Unlike a profile gap, it may pass or fail without being called "gap closed".
    dyn = next((v for k, v in reversed(item.user_properties) if k == "dynamic_gap"), None)
    if dyn and not gap and rep.when == "call" and rep.failed:
        gap = dyn
    if gap and rep.when == "call":
        if rep.failed:
            if any(item.get_closest_marker(m) for m in GAP_AS_XFAIL):
                # with wasxfail set, pytest records it as xfailed: the UI shows an expected gap
                rep.outcome = "skipped"
                rep.wasxfail = gap
            else:
                # fails exactly as the profile predicts -> a PASS; the reason travels in the XML
                rep.outcome = "passed"
                rep.longrepr = None
                item.user_properties.append(("known_gap", gap))
        elif rep.passed:
            rep.outcome = "failed"
            rep.longrepr = ("KNOWN GAP CLOSED: this test passed although the target profile lists it in "
                            f"expected_gaps ({gap}). Remove the entry from tests/poc/targets/<profile>.json.")


@pytest.fixture(scope="module", autouse=True)
def skip_all(testbed_instance):
    testbed = testbed_instance
    if testbed is not None and len(testbed.npu) != 1:
        pytest.skip(f'invalid for "{testbed.name}" testbed')


@pytest.fixture(autouse=True)
def on_prev_test_failure(prev_test_failed, npu):
    """Reset the switch after a failed test (same as upstream test_l2_basic.py)."""
    if prev_test_failed:
        npu.reset()


@pytest.fixture(autouse=True)
def traffic_gate(request, npu):
    """Tests marked 'traffic' are skipped unless the run sends traffic on a forwarding target."""
    if request.node.get_closest_marker("traffic") and not npu.run_traffic:
        pytest.skip("needs --traffic on a forwarding target")


@pytest.fixture(scope="session", autouse=True)
def mld_filter(request):
    if not _mld_wanted(request.config):
        yield
        return
    l2.install_mld_filter()
    yield
    l2.remove_mld_filter()


@pytest.fixture
def poc_ports(request, npu):
    """poc_ports(n) -> the first n port indices of the profile; skips if there are fewer."""
    ports = request.config.stash[PROFILE].get("ports", DEFAULT_PORTS)

    def get(n):
        if len(ports) < n:
            pytest.skip(f"profile provides fewer than {n} ports")
        chosen = ports[:n]
        assert max(chosen) < len(npu.port_oids), f"profile port {max(chosen)} not on this switch"
        return chosen

    return get


@pytest.fixture
def pcap_capture(request, npu):
    """Sniff the dataplane veths during a test; save reports/<target>-<stamp>/<test>.pcap."""
    if not npu.run_traffic:
        yield None
        return
    # imported here so runs without traffic never need scapy
    from scapy.all import AsyncSniffer, wrpcap

    REPORTS.mkdir(exist_ok=True)
    sniffer = AsyncSniffer(iface=PCAP_IFACES, store=True)
    sniffer.start()
    testlog.record(request.config, "pcap_start", ifaces=PCAP_IFACES)
    time.sleep(1)  # let the sniffer attach before the test sends anything
    try:
        yield sniffer
    finally:
        time.sleep(0.5)  # catch late packets
        if sniffer.running:
            sniffer.stop()
        pkts = sniffer.results or []
        # same base name as the test's log file; plain test name when the log is off
        name = testlog.file_stem(request.config, request.node.nodeid) \
            or re.sub(r"[^A-Za-z0-9_.-]", "_", request.node.name)
        folder = testlog.run_dir(request.config) or REPORTS  # one folder per run, so runs don't overwrite
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            folder = REPORTS
        path = folder / f"{name}.pcap"
        wrpcap(str(path), pkts)
        testlog.record(request.config, "pcap", path=str(path), frames=len(pkts))
        print(f"pcap written: {path} ({len(pkts)} packets)")
