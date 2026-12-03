from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_and_users():
    assert client.get("/api/health").json()["ok"]
    assert {u["id"] for u in client.get("/api/users").json()} == {"alice", "hannah", "finn", "casey"}


def test_ask_on_and_off():
    body = {"user_id": "alice", "question": "What do engineers get paid?", "risk_enabled": False}
    off = client.post("/api/ask", json=body | {"authz_enabled": False}).json()
    on = client.post("/api/ask", json=body | {"authz_enabled": True}).json()
    assert off["leaked"] >= 1 and on["leaked"] == 0 and on["blocked"] >= 1


def test_unknown_user_rejected():
    assert client.post("/api/ask", json={"user_id": "mallory", "question": "hi there"}).status_code == 404


def test_attack_scoreboard_and_audit_export():
    board = client.post("/api/attacks/run-all").json()
    assert [c["key"] for c in board["configs"]] == ["none", "analyst", "both"]
    assert not any(r["both"]["leaked"] for r in board["rows"])
    res = client.get("/api/audit/export")
    assert "attachment" in res.headers["content-disposition"]
    assert len(res.json()) >= 15


def test_index_served():
    assert "Harbourline" in client.get("/").text
