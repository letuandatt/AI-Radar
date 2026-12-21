import asyncio

from app.core.context import contextual_thread, request_id, request_scope, run_id, run_scope


async def test_nested_and_concurrent_context():
    async def task():
        with request_scope() as rid:
            await asyncio.sleep(0)
            assert await asyncio.to_thread(request_id.get) == rid
            seen = []
            thread = contextual_thread(lambda: seen.append(request_id.get()))
            thread.start()
            thread.join()
            assert seen == [rid]
            with run_scope() as batch:
                assert request_id.get() is None and run_id.get() == batch
            assert run_id.get() is None and request_id.get() == rid
        assert request_id.get() is None
        return rid

    assert len(set(await asyncio.gather(*(task() for _ in range(12))))) == 12
