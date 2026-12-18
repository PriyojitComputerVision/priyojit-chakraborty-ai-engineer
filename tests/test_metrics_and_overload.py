import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.drift import (
    RETRIEVAL_METRIC_TOLERANCES,
    DriftCheck,
    compare_to_baseline,
    diagnose_drift,
)
from app.evaluation import retrieval_metrics_at_k
from app.load_shedding import OVERLOAD_MESSAGE, should_shed


def _chunks(*pages: int) -> list[dict]:
    return [{"metadata": {"page": page}} for page in pages]


def test_vector_db_metrics_at_5() -> None:
    metrics = retrieval_metrics_at_k(
        _chunks(1, 2, 2, 1, 3), relevant_pages={2}, k=5
    )
    assert metrics["precision_at_5"] == pytest.approx(2 / 5)
    assert metrics["recall_at_5"] == 1.0
    assert metrics["reciprocal_rank"] == 0.5
    assert metrics["hit_at_5"] == 1


def test_precision_uses_returned_chunks_when_index_is_smaller_than_k() -> None:
    metrics = retrieval_metrics_at_k(
        _chunks(2, 2, 1), relevant_pages={1, 2}, k=5
    )
    assert metrics["precision_at_5"] == 1.0
    assert metrics["returned"] == 3


def test_no_relevant_chunk_scores_zero() -> None:
    metrics = retrieval_metrics_at_k(_chunks(1, 1), relevant_pages={2}, k=5)
    assert metrics == {
        "precision_at_5": 0.0,
        "recall_at_5": 0.0,
        "reciprocal_rank": 0.0,
        "hit_at_5": 0,
        "returned": 2,
    }


def _check(name: str, status: str) -> DriftCheck:
    return DriftCheck(name=name, status=status, detail=name)


def test_drift_verdict_no_drift() -> None:
    verdict = diagnose_drift(
        [_check("embedding_model", "ok"), _check("model_quality", "ok")]
    )
    assert verdict.verdict == ["no_drift"]
    assert verdict.label == "NO DRIFT"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("embedding_model", "embedding_drift"),
        ("retrieval_quality", "embedding_drift"),
        ("index_freshness", "data_drift"),
        ("query_similarity", "data_drift"),
        ("model_quality", "model_drift"),
    ],
)
def test_drift_verdict_names_the_drift_type(name: str, expected: str) -> None:
    assert diagnose_drift([_check(name, "alert")]).verdict == [expected]


def test_drift_verdict_combines_and_separates_suspected() -> None:
    verdict = diagnose_drift(
        [
            _check("model_quality", "alert"),
            _check("embedding_model", "alert"),
            _check("query_similarity", "warn"),
            _check("production_outcomes", "skipped"),
        ]
    )
    assert verdict.verdict == ["embedding_drift", "model_drift"]
    assert verdict.suspected == ["data_drift"]
    assert verdict.skipped == ["production_outcomes"]
    assert verdict.label == "EMBEDDING DRIFT + MODEL DRIFT"


def test_vector_db_regression_is_retrieval_quality_alert() -> None:
    baseline = {"vector_db_mrr": 0.9, "vector_db_precision_at_5": 0.8}
    check = compare_to_baseline(
        {"vector_db_mrr": 0.5, "vector_db_precision_at_5": 0.8},
        baseline,
        RETRIEVAL_METRIC_TOLERANCES,
        "retrieval_quality",
    )
    assert check.status == "alert"
    assert diagnose_drift([check]).verdict == ["embedding_drift"]


def test_shed_paths() -> None:
    assert should_shed("/api/chat")
    assert should_shed("/api/contact")
    assert not should_shed("/api/session")
    assert not should_shed("/")


def test_overloaded_server_returns_429_with_retry_after(monkeypatch) -> None:
    monkeypatch.setattr(main_module, "overloaded", lambda settings: True)
    client = TestClient(main_module.app)
    response = client.post(
        "/api/contact",
        json={"name": "A", "email": "a@example.com", "message": "hello there"},
    )
    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(
        main_module.session_settings.overload_retry_after_seconds
    )
    body = response.json()
    assert body["code"] == "overloaded"
    assert body["detail"].startswith("Unfortunately")
    assert "not counted" in OVERLOAD_MESSAGE
    # Cheap pages keep working while the server sheds expensive work.
    assert client.get("/api/session").status_code == 200


def test_overloaded_websocket_does_not_spend_a_question(monkeypatch) -> None:
    monkeypatch.setattr(main_module, "overloaded", lambda settings: True)
    client = TestClient(main_module.app, base_url="http://testserver")
    client.get("/api/session")  # the page starts the session before chatting
    with client.websocket_connect(
        "/api/chat/stream", headers={"origin": "http://testserver"}
    ) as socket:
        socket.send_json({"question": "What does Priyojit work on?"})
        event = socket.receive_json()
    assert event["type"] == "error"
    assert event["code"] == "overloaded"
    assert event["retry_after"] > 0
    status = client.get("/api/session").json()
    assert status["used"] == 0


def test_checkpointer_threads_are_bounded() -> None:
    deleted: list[str] = []

    class Saver:
        def delete_thread(self, thread_id: str) -> None:
            deleted.append(thread_id)

    class Agent:
        checkpointer = Saver()

    main_module._active_threads.clear()
    for index in range(5):
        main_module._touch_thread(Agent(), f"s{index}", limit=3)
    main_module._touch_thread(Agent(), "s2", limit=3)  # refresh keeps it alive
    main_module._touch_thread(Agent(), "s5", limit=3)
    assert deleted == ["s0", "s1", "s3"]
    assert list(main_module._active_threads) == ["s4", "s2", "s5"]
    main_module._active_threads.clear()


def test_check_drift_json_stdout_is_pure_json(monkeypatch, capsys) -> None:
    import json
    import logging
    import sys

    from scripts import check_drift

    monkeypatch.setattr(
        check_drift,
        "data_drift_checks",
        lambda settings, days: [
            _check("embedding_model", "alert"),
            _check("index_freshness", "ok"),
        ],
    )
    monkeypatch.setattr(sys, "argv", ["check_drift", "--json"])
    logging.getLogger("scripts.check_drift").setLevel(logging.INFO)
    with pytest.raises(SystemExit) as exit_info:
        check_drift.main()
    assert exit_info.value.code == 4  # embedding-drift bit
    captured = capsys.readouterr()
    payload = json.loads(captured.out)  # nothing but JSON on stdout
    assert payload["verdict"] == ["embedding_drift"]
    assert payload["label"] == "EMBEDDING DRIFT"
    assert payload["exit_code"] == 4
    assert "DRIFT VERDICT" not in captured.out


def test_daily_reset_times_are_in_ist() -> None:
    from datetime import UTC, date, datetime

    from app.usage import (
        format_ist,
        ist_today,
        next_provider_reset,
        next_site_reset,
    )

    # 20:00 UTC on 10 Dec is already 01:30 AM IST on 11 Dec.
    now = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
    assert ist_today(now) == date(2026, 12, 11)
    assert format_ist(next_site_reset(now)) == "12:00 AM IST, 12 Dec"
    assert format_ist(next_provider_reset(now)) == "5:30 AM IST, 11 Dec"


def test_drift_exit_codes_identify_drift_types() -> None:
    assert diagnose_drift([_check("model_quality", "ok")]).exit_code == 0
    both = diagnose_drift(
        [_check("embedding_model", "alert"), _check("model_quality", "alert")]
    )
    assert both.exit_code == 20
    everything = diagnose_drift(
        [
            _check(name, "alert")
            for name in ("embedding_model", "index_freshness", "model_quality")
        ]
    )
    assert everything.exit_code == 28
