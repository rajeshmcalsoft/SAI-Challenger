"""Track B (L3 unicast routing): Level 1 (control plane) tests.

The tests are in l3_tests/, one file per SAI object type. They are collected here, so node ids,
markers and the run command stay test_poc_l3.py. Import order is run order.
"""

import pytest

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
from .l3_tests.test_route import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_route_create_attrs,
    test_poc_l3_route_default_attrs,
    test_poc_l3_route_create_with_attrs,
    test_poc_l3_route_remove,
)
from .l3_tests.test_next_hop_group import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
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
from .l3_tests.test_route import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_route_set_readback,
    test_poc_l3_route_nexthop_set_readback,
)
from .l3_tests.test_router_interface import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_vlan_rif_create_attrs,
    test_poc_l3_vlan_rif_default_attrs,
    test_poc_l3_vlan_rif_src_mac_default_from_vrf,
    test_poc_l3_vlan_rif_set_readback,
    test_poc_l3_vlan_rif_create_with_attrs,
    test_poc_l3_vlan_rif_remove,
)
from .l3_tests.test_route import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_route_duplicate_rejected,
    test_poc_l3_route_invalid_nexthop_rejected,
    test_poc_l3_route_invalid_nexthop_not_created,
)
from .l3_tests.test_nexthop import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_nexthop_in_use_rejected,
    test_poc_l3_nexthop_remove_after_route_removed,
)
from .l3_tests.test_route import (  # noqa: F401  (collected here; do not sort: same import block, the I001 above covers it)
    test_poc_l3_route_default_create_remove,
)
