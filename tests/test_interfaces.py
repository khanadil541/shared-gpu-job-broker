from pathlib import Path

from fastapi.testclient import TestClient

from broker import provider
from broker.api import create_app
from broker.replay import load_trace, replay


def test_api_job_clock_cancel_and_cost(tmp_path, monkeypatch):
    monkeypatch.setattr(provider, "launch", lambda seed, attempt, burst, now, outage: (outage, 240, False))
    with TestClient(create_app(tmp_path / "api.sqlite")) as client:
        body = {"team": "vision", "client_key": "one", "gpus": 1, "estimated_seconds": 30}
        response = client.post("/api/jobs", json=body)
        assert response.status_code == 201
        job = response.json()
        duplicate = client.post("/api/jobs", json=body)
        assert duplicate.status_code == 200 and duplicate.json()["id"] == job["id"]
        assert client.post("/api/jobs", json={**body, "gpus": 2}).status_code == 409
        assert client.post("/api/jobs", json={**body, "gpus": 3}).status_code == 422
        assert client.post("/api/jobs", json={**body, "gpus": True}).status_code == 422
        assert client.get("/api/state").json()["nodes"][0]["reserved"] == 1
        assert len(client.get("/api/jobs", params={"status": "queued"}).json()) == 1
        assert client.post("/api/clock", json={"mode": "step"}).json()["now"] == 240
        assert client.get("/api/jobs/1").json()["status"] == "running"
        assert client.post("/api/jobs/1/cancel").json()["status"] == "cancelled"
        assert client.post("/api/clock", json={"mode": "drain"}).status_code == 200
        assert client.get("/api/nodes").json() == []
        assert client.get("/api/nodes?include_history=true").json()[0]["status"] == "terminated"
        assert client.get("/api/costs").json()["total_cost_usd"] > 0
        assert client.get("/api/costs?start=300&end=100").status_code == 422
        assert client.get("/api/jobs/999").status_code == 404


def test_trace_validation_and_replay(tmp_path):
    source = Path(__file__).resolve().parents[1] / "data" / "01a_trace.csv"
    records, rejected, inversions = load_trace(source)
    assert (len(records), len(rejected), inversions) == (479, 15, 15)
    assert sum(row["reason"] == "exact duplicate" for row in rejected) == 13
    assert records == sorted(records)
    report = replay(records, tmp_path / "replay.sqlite", seed=42, idle=300, policy="demand")
    assert report["unfinished"] == 0
    assert set(report["teams"]) == {"forecast", "nlp", "platform", "speech", "vision"}
    assert report["node_statuses"]["failed"] > 0


def test_trace_normalizes_offsets_and_rejects_bad_durations(tmp_path):
    source = tmp_path / "trace.csv"
    source.write_text(
        "submitted_at,team,gpus,estimated_minutes,actual_minutes,priority,outcome\n"
        "2025-03-03T06:30:00Z,alpha,1,15,7,normal,succeeded\n"
        "2025-03-03T06:31:00+01:00,beta,2,30,5,high,cancelled\n"
        "2025-03-03T06:30:00Z,alpha,1,15,7,normal,succeeded\n"
        "2025-03-03T07:00:00Z,beta,1,30,0,normal,succeeded\n"
        "bad,beta,1,30,1,normal,succeeded\n"
    )
    records, rejected, inversions = load_trace(source)
    assert [record[2] for record in records] == ["beta", "alpha"]
    assert [row["line"] for row in rejected] == [4, 5, 6]
    assert inversions == 1
