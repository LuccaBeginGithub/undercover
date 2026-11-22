from agent import tracing


def test_claim_session_matches_every_invocation(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-secret")
    monkeypatch.setattr(tracing, "CallbackHandler", lambda: None)

    def session(thread_id: str):
        metadata = tracing.claim_config("CLM-1001", thread_id).get("metadata", {})
        return metadata["langfuse_session_id"]

    assert session("first") == session("first") == "CLM-1001-first"
    assert session("second") == "CLM-1001-second"
