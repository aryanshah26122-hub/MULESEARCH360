import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from threading import Event
from time import sleep

import numpy as np

from backend.runtime_limits import WorkLimiter


def test_limiter_bounds_work_and_keeps_event_loop_responsive():
    async def scenario():
        limiter = WorkLimiter(max_waiting=2)
        started, release = asyncio.Event(), asyncio.Event()
        active = peak = 0

        async def work():
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            started.set()
            await release.wait()
            active -= 1
            return 'done'

        first = asyncio.create_task(limiter.run(work))
        await started.wait()
        second = asyncio.create_task(limiter.run(work))
        await asyncio.sleep(0)
        assert await limiter.run(work) is None
        # A health-check coroutine can still run while work is queued.
        assert await asyncio.wait_for(asyncio.sleep(0, result='healthy'), 1) == 'healthy'
        release.set()
        assert await first == 'done'
        assert await second == 'done'
        assert peak == 1
        assert limiter.waiting == 0

    asyncio.run(scenario())


def test_rule_engine_initializes_only_once_under_concurrency(monkeypatch):
    import backend.app as app
    from backend.rule_engine import RuleEngine

    app._cached_rule_service.cache_clear()
    count = 0
    count_lock = Lock()
    marker = object()

    def construct():
        nonlocal count
        with count_lock:
            count += 1
        sleep(0.05)
        return marker

    monkeypatch.setattr(RuleEngine, 'from_v2', construct)
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            assert all(item is marker for item in pool.map(lambda _: app.rule_service(), range(6)))
        assert count == 1
    finally:
        app._cached_rule_service.cache_clear()


def test_public_health_remains_responsive_during_data_request(monkeypatch):
    import httpx
    import backend.app as app

    entered, release = Event(), Event()
    class Graph:
        def number_of_nodes(self): return 1
        def number_of_edges(self): return 0
    class Service:
        features = [1]
        transfers = [1]
        graph = Graph()
    def slow_service():
        entered.set()
        if not release.wait(5):
            raise RuntimeError('test timed out')
        return Service()

    monkeypatch.setenv('MULETRACE_ENV', 'production')
    monkeypatch.setenv('MULETRACE_REQUIRE_AUTH', '1')
    monkeypatch.setenv('MULETRACE_ORIGIN_SECRET', 'a' * 64)
    monkeypatch.setattr(app, 'service', slow_service)
    monkeypatch.setattr(app, 'verify_session', lambda token: {'username': 'test', 'role': 'analyst'} if token else None)

    async def scenario():
        transport = httpx.ASGITransport(app=app.app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            work = asyncio.create_task(client.get('/api/dataset', headers={'x-muletrace-origin': 'a' * 64}, cookies={'mt_session':'test'}))
            try:
                assert await asyncio.to_thread(entered.wait, 3)
                health = await asyncio.wait_for(client.get('/api/auth/me'), 1)
                assert health.status_code == 200 and health.json() == {'status': 'ok'}
            finally:
                release.set()
            assert (await work).status_code == 200
    asyncio.run(scenario())


def test_prepared_aggregate_avoids_runtime_subprocess(monkeypatch, tmp_path):
    import subprocess
    import backend.app as app

    (tmp_path / 'config').mkdir()
    expected = {'pr_auc': 0.5, 'ring_recovery': {'detected_rings': 2}}
    (tmp_path / 'config' / 'evaluation-aggregate.json').write_text(json.dumps(expected), encoding='utf-8')
    monkeypatch.setattr(app, 'ROOT', tmp_path)
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('unexpected subprocess')))
    app._cached_offline_evaluation.cache_clear()
    try:
        assert app.evaluation_ranking() == expected
        assert app.network_recovery() == expected['ring_recovery']
    finally:
        app._cached_offline_evaluation.cache_clear()


def test_native_contributions_match_tree_explainer():
    import shap
    from backend.investigation import get_investigation

    service = get_investigation()
    explainer = shap.TreeExplainer(service.bundle['model'])
    for account in ('ACC-0251', 'ACC-0491', 'ACC-0931'):
        row = service.row(account)
        expected = explainer.shap_values(row)
        if isinstance(expected, list):
            expected = expected[-1]
        expected = np.asarray(expected)
        if expected.ndim == 3:
            expected = expected[:, :, -1]
        native = service.bundle['model'].booster_.predict(row, pred_contrib=True, num_threads=1)
        np.testing.assert_array_equal(native[:, :-1], expected)
        base = np.asarray(explainer.expected_value).reshape(-1)[-1]
        np.testing.assert_array_equal(native[:, -1], [base])
