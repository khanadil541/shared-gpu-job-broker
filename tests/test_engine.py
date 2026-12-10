from concurrent.futures import ThreadPoolExecutor

import pytest

from broker import provider
from broker.engine import Broker
from broker.metrics import costs


@pytest.fixture
def broker(tmp_path, monkeypatch):
    monkeypatch.setattr(provider, "launch", lambda seed, attempt, burst, now, outage: (outage, 240, False))
    return Broker(tmp_path / "test.sqlite", idle=60)


def submit(sim, team="vision", key="1", gpus=1, seconds=30, priority="normal"):
    return sim.submit(team, key, gpus, seconds, priority)[0]


def test_concurrent_duplicate_submission(broker):
    def send():
        with broker.transaction() as sim:
            job, created = sim.submit("vision", "same", 1, 30, "normal")
            if created:
                sim.schedule()
            return job, created

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(lambda _: send(), range(2)))
    assert sorted(results) == [(1, False), (1, True)]
    with broker.transaction() as sim:
        assert len(sim.inventory()) == 1
        assert len(sim.rows("SELECT * FROM jobs")) == 1


def test_gpu_capacity_and_prevent_duplicate_launch(broker):
    with broker.transaction() as sim:
        first = submit(sim, gpus=2)
        sim.schedule()
        second = submit(sim, key="2", gpus=2)
        sim.schedule()
        sim.schedule()
        [node] = sim.inventory()
        assert (node["capacity"], node["reserved"], node["occupied"]) == (4, 4, 0)
        third = submit(sim, key="3", gpus=2)
        sim.schedule()
        assert sim.job(third)["reserved_node"] != node["id"]
        sim.advance(240)
        assert sim.job(first)["node_id"] == sim.job(second)["node_id"] == node["id"]
        assert all(n["occupied"] + n["reserved"] <= n["capacity"] for n in sim.inventory())


def test_node_limit_and_round_robin(broker):
    with broker.transaction() as sim:
        for i in range(12):
            submit(sim, "alpha", str(i), 8)
        beta = submit(sim, "beta", "1", 8)
        sim.schedule()
        assert len(sim.inventory()) == 10
        assert sim.job(beta)["reserved_node"] is not None
        assert len(sim.rows("SELECT 1 FROM jobs WHERE reserved_node IS NULL")) == 3
        sim.advance()
        assert len(sim.rows("SELECT 1 FROM jobs WHERE status='succeeded'")) == 13


def test_isolation_and_sequential_reuse(broker):
    with broker.transaction() as sim:
        first = submit(sim, "alpha", gpus=2)
        other = submit(sim, "beta", gpus=2, seconds=120)
        sim.schedule()
        sim.advance(240)
        assert sim.job(first)["node_id"] != sim.job(other)["node_id"]
        sim.advance(270)
        third = submit(sim, "charlie", gpus=2)
        sim.schedule()
        assert sim.job(third)["node_id"] == sim.job(first)["node_id"]
        assert sim.job(third)["status"] == "running"


def test_queued_and_running_cancellation(broker):
    with broker.transaction() as sim:
        queued = submit(sim)
        sim.schedule()
        assert sim.cancel(queued)
        assert sim.job(queued)["reserved_node"] is None
        running = submit(sim, key="2")
        sim.schedule()
        sim.advance(240)
        assert sim.job(running)["status"] == "running"
        assert sim.cancel(running)
        assert sim.cancel(running)
        assert sim.inventory()[0]["occupied"] == 0
        sim.advance()
        assert sim.job(queued)["status"] == sim.job(running)["status"] == "cancelled"
        assert not sim.inventory()


def test_stale_idle_event_does_not_reap_running_or_recently_idle_node(broker):
    with broker.transaction() as sim:
        submit(sim)
        sim.schedule()
        sim.advance(270)
        submit(sim, key="2", seconds=50)
        sim.schedule()
        sim.advance(300)  # Stale readiness idle event while running.
        assert sim.inventory()[0]["occupied"] == 1
        sim.advance(330)  # Stale first-job idle event after the second job finished.
        assert sim.inventory()[0]["idle_since"] == 320
        sim.advance(380)
        assert not sim.inventory()


def test_minimum_and_phase_costs_with_cross_team_reuse(broker):
    with broker.transaction() as sim:
        submit(sim, "alpha")
        sim.schedule()
        sim.advance(280)
        submit(sim, "beta", seconds=60)
        sim.schedule()
        sim.advance()
        alpha, beta = costs(sim, 0, sim.now + 1)["teams"].values()
        assert alpha["phases"] == pytest.approx({
            "startup": 240 / 3600, "running": 30 / 3600, "idle": 10 / 3600,
        })
        assert beta["phases"] == pytest.approx({
            "running": 60 / 3600, "idle": 60 / 3600, "minimum": 200 / 3600,
        })
        assert beta["gpu_hours"] == pytest.approx(60 / 3600)
        assert costs(sim, 270, 280)["total_cost_usd"] == pytest.approx(10 / 3600)
        assert costs(sim, 399, 400)["total_cost_usd"] == pytest.approx(1 / 3600)
        assert costs(sim, 400, 401)["total_cost_usd"] == pytest.approx(200 / 3600)


def test_outage_retry_and_startup_failure_recover_across_restart(tmp_path, monkeypatch):
    def burst_then_failure(seed, attempt, burst, now, outage):
        if attempt == 1:
            return now + 60, None, False
        if now < outage:
            return outage, None, False
        return outage, 900 if attempt == first_successful_attempt else 240, attempt == first_successful_attempt

    now, first_successful_attempt = 0, 1
    while now < 60:
        now += provider.retry_delay(42, first_successful_attempt, first_successful_attempt)
        first_successful_attempt += 1
    monkeypatch.setattr(provider, "launch", burst_then_failure)

    path = tmp_path / "restart.sqlite"
    with Broker(path).transaction() as sim:
        job = submit(sim)
        sim.schedule()
        retry_at = sim.state()["retry_at"]
        assert 7 <= retry_at <= 15
        assert not sim.inventory()
        sim.advance(retry_at)
        assert sim.state()["attempts"] == 2
    with Broker(path, seed=123).transaction() as sim:
        assert sim.now == retry_at and sim.state()["seed"] == 42
        sim.advance(now)
        assert sim.inventory()[0]["reserved"] == 1
        sim.advance(now + 900)
        [failed, provisioning] = sim.inventory(active_only=False)
        assert failed["status"] == "failed"
        assert sim.job(job)["reserved_node"] == provisioning["id"]
    with Broker(path).transaction() as sim:
        sim.advance()
        assert sim.job(job)["status"] == "succeeded"
        assert costs(sim, 0, sim.now + 1)["teams"]["vision"]["phases"]["startup"] == pytest.approx(1140 / 3600)


def test_event_transaction_rolls_back_on_exception(broker):
    with broker.transaction() as sim:
        job = submit(sim)
        sim.schedule()
    with pytest.raises(RuntimeError), broker.transaction() as sim:
        sim.advance(240)
        raise RuntimeError("service stopped before commit")
    with broker.transaction() as sim:
        assert sim.now == 0
        assert sim.job(job)["status"] == "queued"
        sim.advance(240)
        assert sim.job(job)["status"] == "running"


def test_scheduler_does_not_use_execution_outcome_before_completion(broker):
    with broker.transaction() as sim:
        job, _ = sim.submit("vision", "trace", 1, 900, "normal", execution=(60, "failed"))
        sim.schedule()
        sim.advance(299)
        assert sim.job(job)["status"] == "running"
        sim.advance(300)
        assert sim.job(job)["status"] == "failed"


def test_best_fit_uses_smallest_compatible_ready_capacity(broker):
    with broker.transaction() as sim:
        large = submit(sim, key="large", gpus=8)
        small = submit(sim, key="small", gpus=4)
        sim.schedule()
        sim.advance(270)
        new_job = submit(sim, key="new", gpus=2)
        sim.schedule()
        assert sim.job(new_job)["node_id"] == sim.job(small)["node_id"]
        assert sim.job(new_job)["node_id"] != sim.job(large)["node_id"]


def test_priority_ages_while_at_node_limit(broker):
    with broker.transaction() as sim:
        for i in range(10):
            submit(sim, key=f"running-{i}", gpus=8, seconds=2400)
        sim.schedule()
        old = submit(sim, key="old", gpus=8, priority="low")
        sim.advance(2330)
        recent = submit(sim, key="recent", gpus=8, priority="high")
        sim.advance(2640)
        assert sim.job(old)["node_id"] < sim.job(recent)["node_id"]
