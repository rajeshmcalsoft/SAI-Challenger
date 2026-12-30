"""Values and helpers of the L3 tests that more than one file in l3_tests uses."""

import pytest

from ..lib import data

D = data.load("l3")  # test-chosen values: tests/poc/data/l3.json
NEIGHBOR_IP = D.neighbor.ip
NEIGHBOR_MAC = D.neighbor.mac
NEIGHBOR_IP_2 = D.neighbor.ip_2
NEIGHBOR_MAC_2 = D.neighbor.mac_2
NEIGHBOR_IP_V6 = D.neighbor.ip_v6
ROUTE_V4 = D.route.v4
ROUTE_V6 = D.route.v6
ROUTE_V4_HOST = D.route.v4_host
ROUTE_V6_HOST = D.route.v6_host
ROUTE_V4_DEFAULT = D.route.v4_default
ROUTE_V6_DEFAULT = D.route.v6_default

# defined by the SAI spec, so they stay here
PACKET_ACTION = "SAI_ROUTE_ENTRY_ATTR_PACKET_ACTION"
FORWARD = "SAI_PACKET_ACTION_FORWARD"
DROP = "SAI_PACKET_ACTION_DROP"
TRAP = "SAI_PACKET_ACTION_TRAP"
NEXT_HOP_ID = "SAI_ROUTE_ENTRY_ATTR_NEXT_HOP_ID"
SUCCESS = "SAI_STATUS_SUCCESS"
NULL_OID = "oid:0x0"


# IP address families of the neighbor and next hop tests
IP_FAMILIES = [
    pytest.param(NEIGHBOR_IP, id="v4"),
    pytest.param(NEIGHBOR_IP_V6, id="v6"),
]


def _assert_src_mac_not_switch_mac(npu, attr, value):
    # SRC_MAC_ADDRESS defaults to the switch SRC_MAC_ADDRESS. If the test value
    # were the same, reading it back would not prove anything.
    if attr == "SAI_VIRTUAL_ROUTER_ATTR_SRC_MAC_ADDRESS":
        switch_mac = npu.get(npu.switch_oid, ["SAI_SWITCH_ATTR_SRC_MAC_ADDRESS", "00:00:00:00:00:00"]).value()
        assert value.lower() != switch_mac.lower(), "test SRC_MAC must differ from the switch SRC_MAC (the default)"
