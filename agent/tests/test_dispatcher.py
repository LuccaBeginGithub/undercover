from contextlib import nullcontext

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables import RunnableLambda

from agent import checkpoints
from agent.dispatcher import dispatch


def test_claim_trace_is_independent_of_dispatcher():
    roots = []

    class Trace(BaseCallbackHandler):
        def on_chain_start(self, serialized, inputs, *, parent_run_id=None, **kwargs):
            roots.append(parent_run_id)

    def work(claim_id: str, run_id: str):
        runnable = RunnableLambda(lambda value: value)
        runnable.invoke(
            claim_id, {"callbacks": [Trace()], "metadata": {"run_id": run_id}}
        )

    dispatch(lambda: ["first", "second"], work, "run", 2)
    assert roots == [None, None]


def test_postgres_savers_share_one_bounded_pool(monkeypatch):
    used_pools = []

    class Pool:
        @classmethod
        def __class_getitem__(cls, _):
            return cls

        def __init__(self, **options):
            assert options["max_size"] == 4
            assert options["timeout"] > 0
            assert options["kwargs"]["prepare_threshold"] is None

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def connection(self):
            return nullcontext(self)

        def transaction(self):
            return nullcontext()

        def execute(self, _):
            return None

    class Saver:
        def __init__(self, pool):
            used_pools.append(pool)

        def setup(self):
            return None

    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setattr(checkpoints, "ConnectionPool", Pool)
    monkeypatch.setattr(checkpoints, "ScopedPostgresSaver", Saver)
    with checkpoints.saver_factory() as create:
        first, second = create(), create()
        assert first is not second
        assert len(used_pools) == 3
        assert all(pool is used_pools[0] for pool in used_pools)
