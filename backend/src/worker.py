"""Отдельный процесс выполнения графа и доставки outbox."""

import asyncio
import json
import logging
import signal
from contextlib import suppress
from uuid import uuid4

import httpx
import psycopg

from src.agent.graph import Agent
from src.agent.llm import DependencyError, ModelClient, current_usage
from src.contracts import Usage
from src.persistence.repository import Repository
from src.rag import create_rag
from src.settings import Settings, endpoint

logger = logging.getLogger("loan_agent.worker")


class RestartWorker(Exception):
    """После потери lease/дедлайна не накапливаем незавершённые RAG-потоки."""


async def execute_job(repo, agent, job, settings):
    job["usage"] = Usage.model_validate((job.get("result") or {}).get("usage", {}))
    if job.get("status") == "running":
        job["usage"].complete = False

    async def execute():
        current_usage.set(job["usage"])
        history = await asyncio.to_thread(repo.context, job)
        owner = job.get("principal_id", "")
        if owner.startswith("sandbox:"):
            owner = "bank:" + owner.removeprefix("sandbox:")
        return await agent.run(job["text"], history, owner)

    async def monitor():
        while True:
            await asyncio.sleep(settings.lease_seconds / 3)
            if not await asyncio.to_thread(repo.heartbeat, job):
                return

    execution = asyncio.create_task(execute())
    heartbeat = asyncio.create_task(monitor())
    try:
        done, _ = await asyncio.wait(
            {execution, heartbeat}, timeout=settings.run_timeout,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if heartbeat in done:
            # Включает ошибку БД: право на публикацию больше не считаем подтверждённым.
            if not heartbeat.cancelled():
                heartbeat.exception()
            raise RestartWorker("lease_lost")
        if execution not in done:
            await asyncio.to_thread(repo.fail, job, "run_timeout", True)
            raise RestartWorker("run_timeout")
        try:
            result = execution.result()
        except DependencyError as exc:
            await asyncio.to_thread(repo.fail, job, exc.code, exc.retryable)
            logger.warning("run=%s error=%s", job["id"], exc.code)
        except psycopg.Error:
            await asyncio.to_thread(repo.fail, job, "database_unavailable", True)
        except Exception:
            await asyncio.to_thread(repo.fail, job, "agent_error", False)
            logger.error("run=%s error=agent_error", job["id"])
        else:
            if not await asyncio.to_thread(repo.complete, job, result):
                raise RestartWorker("lease_lost")
            logger.info("run=%s outcome=%s", job["id"], result.outcome)
    finally:
        for task in (execution, heartbeat):
            task.cancel()
        await asyncio.gather(execution, heartbeat, return_exceptions=True)


async def deliver_handoff(repo, job, settings, client):
    ticket, retry = None, False
    if job["attempt"] <= settings.max_attempts:
        headers = {"Idempotency-Key": str(job["id"])}
        if settings.handoff_token:
            headers["Authorization"] = "Bearer " + settings.handoff_token
        try:
            async with asyncio.timeout(30):
                async with client.stream(
                    "POST", endpoint(settings.handoff_url), json=job["payload"], headers=headers,
                ) as response:
                    retry = response.status_code in {429, 500, 502, 503, 504}
                    if response.status_code in {200, 201}:
                        body = bytearray()
                        async for part in response.aiter_bytes():
                            body.extend(part)
                            if len(body) > 200_000:
                                raise ValueError("oversized_response")
                        value = json.loads(body)
                        candidate = value.get("ticket_id") if isinstance(value, dict) else None
                        if isinstance(candidate, str) and 1 <= len(candidate.strip()) <= 200:
                            ticket = candidate.strip()
        except (httpx.HTTPError, TimeoutError):
            retry = True
        except (ValueError, TypeError):
            pass
    await asyncio.to_thread(repo.finish_handoff, job, ticket, retry)


async def serve(settings):
    repo = Repository(settings)
    await asyncio.to_thread(repo.ready)
    rag = create_rag()
    model = ModelClient(settings)
    agent = Agent(settings, model, rag)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))

    async def pause():
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), settings.poll_seconds)

    async def jobs():
        owner = uuid4()
        while not stop.is_set():
            job = await asyncio.to_thread(repo.claim, owner)
            if job:
                await execute_job(repo, agent, job, settings)
            else:
                await pause()

    async def handoffs():
        owner = uuid4()
        async with httpx.AsyncClient(
            timeout=20, follow_redirects=False, trust_env=False,
        ) as client:
            while not stop.is_set():
                job = (await asyncio.to_thread(repo.claim_handoff, owner)
                       if settings.handoff_url else None)
                if job:
                    await deliver_handoff(repo, job, settings, client)
                else:
                    await pause()

    tasks = [asyncio.create_task(jobs()), asyncio.create_task(handoffs())]
    try:
        await asyncio.gather(*tasks)
    finally:
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await model.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # Не включаем HTTP debug: заголовки и тексты не должны попадать в журнал.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    try:
        asyncio.run(serve(Settings.from_env()))
    except KeyboardInterrupt:
        pass
    except RestartWorker as exc:
        logger.warning("worker_restart reason=%s", str(exc))
        raise SystemExit(75) from None
    except Exception:
        logger.error("worker_stopped: проверьте настройки, миграции и доступность БД")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
