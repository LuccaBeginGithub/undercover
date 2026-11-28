from threading import Event

from langgraph.store.memory import InMemoryStore

from agent.copilot_memory import PENDING, HandlerMemory, HandlerNotes
from undercover_core.memory import CUSTOMER_NAMESPACE, HANDLER_NAMESPACE


def test_handler_memory_is_durable_scoped_and_grounded():
    store = InMemoryStore()
    extracted = []

    def extract(message, answer):
        extracted.append((message, answer))
        return HandlerNotes(
            preferences=["Use short bullet points."],
            facts=[
                "Tracking CLM-1001",
                "Tracking CLM-9999",
                "Contact me at fake@example.test.",
            ],
        )

    store.put((CUSTOMER_NAMESPACE, "HND-01"), "old", {"notes": ["Customer record"]})
    name = "HND-01"
    statement = "I prefer short bullet points and I'm tracking CLM-1001."
    HandlerMemory(store, extractor=extract).enqueue(
        name, "turn", statement, "I'll use bullets."
    )
    with_pending = store.get(PENDING, "turn")
    assert with_pending
    assert set(with_pending.value) == {"handler_id", "message", "answer"}
    fresh = HandlerMemory(store, extractor=extract)
    fresh.process("turn")
    fresh.process("turn")
    assert extracted == [(statement, "I'll use bullets.")]
    assert store.get(PENDING, "turn") is None
    assert fresh.search(name, "What format do I prefer?") == [
        {"kind": "preferences", "text": "Use short bullet points."},
        {"kind": "facts", "text": "Tracking CLM-1001"},
    ]
    assert fresh.search("HND-02", "What format do I prefer?") == []


def test_memory_skips_credentials_and_unrelated_queries():
    store = InMemoryStore()
    worker = HandlerMemory(store)
    worker.enqueue("HND-01", "one", "Read the claim.", "A customer record.")
    worker.enqueue("HND-01", "two", "Remember that eyJfake.first.second", "Bearer")
    worker.enqueue(
        "HND-01", "three", "I prefer short tables.", "The payout was $1,000."
    )
    assert sorted(item.key for item in store.search(PENDING)) == ["three"]
    pending = store.get(PENDING, "three")
    assert pending
    assert pending.value["answer"] == ""
    assert store.search((HANDLER_NAMESPACE, "HND-01")) == []


def test_worker_extracts_a_durable_queue_item():
    store = InMemoryStore()
    stop = Event()

    def extract(_message, _answer):
        stop.set()
        return HandlerNotes(preferences=["Use short tables."], facts=[])

    memory = HandlerMemory(store, extractor=extract)
    memory.enqueue("HND-01", "turn", "I prefer short tables.", "I will use them.")
    memory.work(stop)
    assert memory.search("HND-01", "How should answers be formatted?") == [
        {"kind": "preferences", "text": "Use short tables."},
    ]
