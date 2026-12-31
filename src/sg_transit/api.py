"""Versioned public boundary for applications consuming the routing backend.

The backend owns tool schemas, source validation, candidate ranking and route
evidence. Applications own language models, consent, UI and conversation state.
No model provider or application package is imported here.
"""
from .gateway import TransitTools, reject_constant, main as tools_main
from .tool_contract import CATALOG
from .snapshot_reference import SGT
from experiments.local_planner import UserError

API_VERSION = 1

__all__ = ['API_VERSION', 'CATALOG', 'TransitTools', 'UserError', 'SGT',
           'reject_constant', 'tools_main']
