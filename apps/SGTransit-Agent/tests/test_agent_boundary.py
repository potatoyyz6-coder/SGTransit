"""Enforce the reviewed backend entry points rather than importing its internals."""
import ast
from pathlib import Path

from sg_transit.api import API_VERSION, CATALOG
from agent.tools import TransitTools


def test_application_uses_only_public_backend_entry_points():
    root = Path(__file__).resolve().parents[1]
    for folder in ('agent', 'transit_companion'):
        for file in (root/folder).glob('*.py'):
            tree = ast.parse(file.read_text(encoding='utf-8-sig'))
            for node in ast.walk(tree):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                for name in names:
                    assert name.split('.')[0] not in {'experiments', 'data'}, file
                    if name.startswith('sg_transit'):
                        assert name in {'sg_transit.api', 'sg_transit.companion_api'}, file
                if folder == 'agent' and isinstance(node, ast.Attribute):
                    assert node.attr != 'planner', file
    assert not (root/'data').exists()
    assert not (root/'src/sg_transit').exists()


def test_backend_contract_is_explicit_and_original_read_only_tools_remain():
    assert API_VERSION == 1
    assert len(CATALOG) == 7
    gateway = TransitTools()
    result = gateway.call({'tool':'transit_service_pattern',
                           'arguments':{'service_no':'151','direction':'2','limit':1}})
    assert result['ok'] and result['evidence']['api_calls'] == 0
    assert gateway.call({'tool':'run_shell','arguments':{}})['error']['code'] == 'tool_unavailable'
