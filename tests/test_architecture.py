"""Public entry points, isolation and extension boundaries for a clean checkout."""
import ast
import asyncio
import inspect
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / 'team_capabilities'
FERN = ROOT / 'Fern-DST' / 'python'
sys.path.insert(0, str(FERN))


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
        if isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
        elif isinstance(node, ast.Import):
            yield from (name.name for name in node.names)


class Layout(unittest.TestCase):
    def test_imports_use_packages(self):
        names = {p.stem for p in EXT.glob('*/*.py')} - {'__init__'}
        for path in EXT.rglob('*.py'):
            for mod in imports(path):
                self.assertNotIn(mod.split('.')[0], names, f'flat import from {path.name}')
                if mod.startswith('team_capabilities.'):
                    dest = ROOT.joinpath(*mod.split('.'))
                    self.assertTrue(dest.with_suffix('.py').is_file() or (dest/'__init__.py').is_file(),mod)

    def test_fern_can_stand_alone(self):
        for package in ('mcp_agent','executor','transport','common','mcp_server'):
            for p in (FERN/package).rglob('*.py'):
                self.assertFalse(any(mod.split('.')[0]=='team_capabilities' for mod in imports(p)),str(p))

    def test_strategy_cannot_submit_actions(self):
        for p in (EXT/'perception/buddy_strategy.py', EXT/'planning/buddy_campaign.py'):
            for mod in imports(p):
                self.assertFalse(mod.startswith(('team_capabilities.execution','team_capabilities.voice',
                                                 'mcp_server','transport','executor')),mod)

    def test_injection_is_session_local(self):
        from team_capabilities.runtime.controller import client_class
        from team_capabilities.planning.model_backend import backend_class
        from mcp_agent import planning_client, companion_agent, external_backends
        base=planning_client.PlanningClient
        provider=external_backends.ExternalAgentBackend
        self.assertTrue(issubclass(backend_class(external_backends),provider))
        self.assertIs(external_backends.ExternalAgentBackend,provider)
        for voice, mic in ((False,False),(True,False),(True,True)):
            client=client_class(base, voice=voice, microphone=mic)
            self.assertIs(planning_client.PlanningClient,base)
            self.assertTrue(issubclass(client,base))
            self.assertTrue(client.local_foraging)
            self.assertEqual(getattr(client,'cloud_audio',False),voice)
        for fn in (companion_agent.main,companion_agent.run,planning_client.run_planning_loop):
            self.assertIn('client_factory',inspect.signature(fn).parameters)

    def test_fern_calls_the_injected_client(self):
        from mcp_agent.planning_client import run_planning_loop
        calls=[]
        class Client:
            def __init__(self, client, *, external_backend, companion_model):
                calls.append(external_backend)
            async def cycle(self):
                calls.append('cycle')
            def close(self):
                calls.append('close')
        asyncio.run(run_planning_loop(None,poll=0,max_cycles=1,external_backend='fixture',client_factory=Client))
        self.assertEqual(calls,['fixture','cycle','close'])
