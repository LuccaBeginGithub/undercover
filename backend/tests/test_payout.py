import json

from fastapi.testclient import TestClient

from backend import store
from backend.main import app
from backend.payout import Line, work_out_payout

PATH = "/api/claims/CLM-1001/calculate-payout"


def test_payout_order_and_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "payout.db"))
    with TestClient(app) as client:
        result = client.post(
            PATH,
            json={
                "benefit": "baggage",
                "lines": [{"description": "Bag", "amount": 400, "kind": "item"}],
                "paid_by_others": 40,
            },
        )
        assert result.status_code == 200
        assert result.json()["payout"] == 210
        assert [line["amount"] for line in result.json()["calculation"]] == [
            300,
            -40,
            -50,
        ]

        def medical(amount, recovery=0):
            return client.post(
                PATH,
                json={
                    "benefit": "emergency_medical",
                    "lines": [
                        {"description": "Bill", "amount": amount, "kind": "expense"}
                    ],
                    "paid_by_others": recovery,
                },
            ).json()

        assert medical(1050)["needs_sign_off"] is False
        assert medical(1050.01)["needs_sign_off"] is True
        assert medical(100, 150)["payout"] == 0
        with store.database(write=True) as db:
            db.exec_driver_sql(
                "UPDATE settings SET value=? WHERE key='limit_cents'",
                (json.dumps(110000),),
            )
        assert medical(1050.01)["needs_sign_off"] is False


def test_line_limits_and_benefit_caps():
    policy = {
        "plan": "premium",
        "add_ons": ["electronics_plus"],
        "travelers": ["One", "Two"],
        "trip": {"trip_cost": 500},
    }
    costs = [
        Line(description="Two nights", amount=1000, kind="hotel", nights=2),
        Line(
            description="Two days of meals",
            amount=200,
            kind="meals_without_receipts",
            hours=30,
        ),
    ]
    delay = work_out_payout(policy, "trip_delay", costs, 0, 1000)
    assert [step["amount"] for step in delay["calculation"]][:2] == [700, 140]
    baggage = work_out_payout(
        policy,
        "baggage",
        [
            Line(description="Phone", amount=5000, kind="electronics"),
            Line(description="Cash", amount=70, kind="cash"),
            Line(description="More cash", amount=70, kind="cash"),
        ],
        0,
        1000,
    )
    assert baggage["calculation"][0]["amount"] > 300
    assert baggage["calculation"][1]["amount"] == 100
    cancel = work_out_payout(
        policy,
        "trip_cancellation",
        [
            Line(description="Trip", amount=800, kind="expense"),
        ],
        0,
        1000,
    )
    assert cancel["payout"] == 500
