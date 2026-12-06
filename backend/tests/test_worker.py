import asyncio
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest

from src.agent.llm import DependencyError
from src.settings import Settings
from src.worker import RestartWorker, deliver_handoff, execute_job


class Repo:
    def __init__(self):
        self.failures = []
        self.results = []
        self.deliveries = []

    def context(self, job):
        return []

    def heartbeat(self, job):
        return True

    def complete(self, job, result):
        self.results.append(result)
        return True

    def fail(self, job, code, retryable):
        self.failures.append((code, retryable))
        return True

    def finish_handoff(self, job, ticket, retry):
        self.deliveries.append((ticket, retry))


def test_deadline_cancels_execution_and_requires_worker_restart():
    class SlowAgent:
        async def run(self, *args):
            await asyncio.sleep(10)

    cfg = replace(Settings(database_url="unused"), run_timeout=1)
    repo = Repo()
    with pytest.raises(RestartWorker, match="run_timeout"):
        asyncio.run(execute_job(repo, SlowAgent(), {"id": uuid4(), "text": "test"}, cfg))
    assert repo.failures == [("run_timeout", True)]
    assert not repo.results


def test_transient_model_failure_is_retried_without_publishing():
    class FailingAgent:
        async def run(self, *args):
            raise DependencyError("llm_unavailable", True)

    repo = Repo()
    asyncio.run(execute_job(repo, FailingAgent(), {"id": uuid4(), "text": "test"},
                            Settings(database_url="unused")))
    assert repo.failures == [("llm_unavailable", True)]
    assert not repo.results


@pytest.mark.parametrize("status,body,retry", [
    (503, {}, True), (302, {}, False), (401, {}, False), (200, {"wrong": "value"}, False),
])
def test_handoff_does_not_report_success_for_failed_delivery(status, body, retry):
    async def scenario():
        repo = Repo()
        cfg = Settings(database_url="unused", handoff_url="http://127.0.0.1/operator")
        job = {"id": uuid4(), "attempt": 1, "payload": {"question": "synthetic"}}
        transport = httpx.MockTransport(lambda _: httpx.Response(status, json=body))
        async with httpx.AsyncClient(transport=transport) as client:
            await deliver_handoff(repo, job, cfg, client)
        assert repo.deliveries == [(None, retry)]
    asyncio.run(scenario())
