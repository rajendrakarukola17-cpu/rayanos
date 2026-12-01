"""Inspect loaded Celina origins at collection, teardown and session finish.

This does not trace transient imports or child interpreters.
"""
import os
import sys
import pytest
ROOT=os.path.realpath(os.environ['GATE46_WORKTREE'])
OUTSIDE=set(); SEEN=set(); DEFERRED=set()
def inspect():
    for name,module in list(sys.modules.items()):
        if name != 'celina_pkg' and not name.startswith('celina_pkg.'):
            continue
        origin=getattr(module,'__file__',None)
        if not origin or not isinstance(origin,(str,bytes,os.PathLike)):
            continue
        try:
            path=os.path.realpath(origin)
            if os.path.commonpath((ROOT,path)) != ROOT:
                OUTSIDE.add((name,path))
            SEEN.add(path)
        except (OSError,TypeError,ValueError):
            DEFERRED.add((name,str(origin)))
def pytest_collection_finish(session):
    inspect()
@pytest.hookimpl(trylast=True)
def pytest_runtest_teardown(item,nextitem):
    inspect()
def pytest_sessionfinish(session,exitstatus):
    inspect()
    for name,origin in DEFERRED:
        try:
            path=os.path.realpath(origin)
            if os.path.commonpath((ROOT,path)) != ROOT:
                OUTSIDE.add((name,path))
        except (OSError,TypeError,ValueError):
            OUTSIDE.add((name,origin))
    print(f'LOADED_CELINA_ORIGINS_INSPECTED={len(SEEN)}')
    print(f'LOADED_CELINA_ORIGINS_OUTSIDE_WORKTREE={len(OUTSIDE)}')
    for name,path in sorted(OUTSIDE): print(f'OUTSIDE {name} {path}')
    if OUTSIDE or not SEEN: session.exitstatus=1
