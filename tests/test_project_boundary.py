"""Algorithm imports must not depend on application modules in this repository."""
import ast
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def test_backend_has_no_application_imports():
    forbidden = {'agent', 'transit_companion'}
    for directory in ('src/sg_transit', 'experiments'):
        for file in (ROOT/directory).glob('*.py'):
            for node in ast.walk(ast.parse(file.read_text(encoding='utf-8-sig'))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                assert not any(n.split('.')[0] in forbidden for n in names), file


def test_public_gateway_operates_when_application_imports_are_blocked():
    script = '''
import importlib.abc
import sys
class BlockApplications(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'agent', 'transit_companion'}:
            raise ImportError('Application imports forbidden')
sys.meta_path.insert(0, BlockApplications())
from sg_transit.api import API_VERSION, TransitTools
assert API_VERSION == 1
host = TransitTools()
result = host.call({'tool':'transit_plan','arguments':{
    'network':'city','origins':[{'stop':'16189'}],
    'destinations':[{'stop':'16189'}],'departure_time':'2026-10-31T10:00:00+08:00'}})
assert result['ok'] and result['data']['routes'][0]['estimated_total_minutes'] == 0
assert host.stop_name('city', '16189') == 'Information Technology'
host.ensure_plan(result['data']['plan_id'])
assert host.plan_count == 1
print('independent backend OK')
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=ROOT,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
