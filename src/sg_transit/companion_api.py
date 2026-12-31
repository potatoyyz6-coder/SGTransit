"""Legacy companion bridge v1, separate from the read-only chat tool contract.

Only the two original cases support journey actions. These Python helpers do
not authorize LTA collection or notifications. The application must retain its
explicit user-action gates. New routing/ETA/RL logic belongs in the backend.
This bridge exposes typed legacy state; it is not a remote JSON protocol.
"""
from experiments.local_planner import (
    LocalPlanner, UserError, expanded, remaining_estimate, suffix_route,
)
from experiments.blk18_cde_case import LIMITED
from .routing import route_key, SearchBudgetExceeded, RoutingParameters
from .snapshot_reference import FrozenForecasts, snapshot_estimate, SGT
from .models import Stop, TransitService, TransitNetwork, Leg, Route
from .lta import BusArrival

COMPANION_API_VERSION = 1
