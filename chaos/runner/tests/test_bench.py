"""SRE-Bench scoring (step 9.2): pure functions, no cluster, no LLM."""

from datetime import datetime, timezone

from runner.bench import correlated, versions, chart, last_rollout_answer, plan, score, summarise, wilson


def test_plan_is_seeded_and_balanced_per_round():
    p = plan(["a", "b", "c"], 3, seed=7)
    assert p == plan(["a", "b", "c"], 3, seed=7) and len(p) == 9
    for i in range(3):
        assert sorted(p[3 * i:3 * i + 3]) == ["a", "b", "c"]


def test_wilson_intervals():
    lo, hi = wilson(8, 10)
    assert 0.48 < lo < 0.50 and 0.94 < hi < 0.95          # 8/10: anywhere from ~49 % to ~94 %
    assert wilson(0, 0) == (0.0, 0.0)
    assert wilson(48, 48)[1] > 0.999999 and wilson(48, 48)[0] > 0.92   # even 48/48 isn't "100 % certain"


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def test_last_rollout_baseline_blames_the_most_recent_change_in_30_min():
    now = 1_800_000_000.0
    snap = {"at": now, "last_rollout": {"cart": iso(now - 120), "catalog": iso(now - 600), "gateway": iso(now - 7200)}}
    assert last_rollout_answer(snap) == {"fault_type": "bad_deploy", "root_cause_service": "cart"}
    old = {"at": now, "last_rollout": {"cart": iso(now - 3600)}}
    assert last_rollout_answer(old) == {"fault_type": "none", "root_cause_service": "none"}
    assert last_rollout_answer({"at": now, "last_rollout": {"orders": iso(now - 60)}})["root_cause_service"] == "unknown"


def result(scenario, truth, answer, ok, inj=1000.0, snap=None, remediation=None):
    from runner.evaluate import grade
    t = dict(zip(("fault_type", "root_cause_service"), truth.split("/")))
    a = dict(zip(("fault_type", "root_cause_service"), answer.split("/")))
    return {"scenario": scenario, "truth": t, "answer": a, "grade": grade(t, a), "injected_at": inj,
            "recovered_at": inj + 200, "at_page": snap, "timing": {"answered_after_injection_s": 90},
            "investigation": {"remediation": remediation} if remediation else {}}


def test_score_grades_agent_baselines_correlator_and_mttr():
    snap = {"at": 1045.0, "last_rollout": {"cart": iso(1045.0 - 100)}}       # the decoy: cart restarted
    rs = [result("delay-catalog-after-cart-restart", "network_latency/catalog", "network_latency/catalog", True, snap=snap),
          result("bad-deploy-catalog-errors", "bad_deploy/catalog", "bad_deploy/catalog", True, inj=5000.0,
                 snap={"at": 5045.0, "last_rollout": {"catalog": iso(5000.0)}},
                 remediation={"outcome": "done", "ended": datetime.fromtimestamp(5180.0, timezone.utc).isoformat()}),
          result("no-fault-false-alarm", "none/none", "bad_deploy/catalog", False, inj=9000.0)]
    incidents = [{"start": 1030.0, "end": 1300.0, "suspects": [["cart", 3], ["catalog", 2]], "top_service": "cart"},
                 {"start": 5020.0, "end": 5300.0, "suspects": [["catalog", 5]], "top_service": "catalog"}]
    sc = score(rs, incidents)
    r0, r1, r2 = sc["rows"]
    assert r0["agent"] and not r0["baseline_last_rollout"]                    # the baseline fell for the decoy
    assert (r0["corr_top1"], r0["corr_top3"], r0["mttd_s"]) == (False, True, 30.0)
    assert r1["baseline_last_rollout"] and r1["mttr_s"] == 180.0 and r1["remediation"] == "done"
    assert r2["kind"] == "negative" and not r2["agent"] and r2["mttd_s"] is None
    sm = summarise(sc["rows"])
    assert sm["all"]["agent"]["k"] == 2 and sm["negative"]["agent"]["n"] == 1 and sm["median_mttr_s"] == 180.0
    assert sm["all"]["corr_top3"] == {"k": 2, "n": 2, "pct": 100, "ci": sm["all"]["corr_top3"]["ci"]}


def test_charts_are_written(tmp_path):
    rows = score([result("delay-catalog", "network_latency/catalog", "network_latency/catalog", True),
                  result("no-fault-false-alarm", "none/none", "none/none", True)], None)["rows"]
    assert chart(summarise(rows), rows, tmp_path) == ["accuracy.png", "per-scenario.png"]
    assert (tmp_path / "accuracy.png").stat().st_size > 5000


def test_an_agent_that_never_started_is_not_counted(monkeypatch):
    from runner import bench

    class Coll:
        def __init__(self): self.updated = []
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def find_one(self, q): return {"plan": ["delay-cart", "delay-cart"]}
        def find(self, *a, **k): return []
        def update_one(self, q, u): self.updated.append(u)
    c = Coll()
    monkeypatch.setattr(bench.store, "collection", lambda n: c)
    monkeypatch.setattr(bench.store, "agent_results_collection", lambda: c)
    monkeypatch.setattr(bench, "code_version", lambda: {"commit": "x", "dirty": False})
    monkeypatch.setattr(bench, "prompt_version", lambda: "p")
    monkeypatch.setattr(bench, "reset_shop", lambda log=None: [])
    monkeypatch.setattr(bench, "wait_calm", lambda log=None: 2.0)
    calls = []
    monkeypatch.setattr(bench, "one_run", lambda *a, **k: calls.append(1) or
                        {"run_id": "r", "agent": {"error": "GEMINI_API_KEY is not set", "tool_calls": 0}})
    bench.run("b", 2, spacing=0, log=lambda m: None)
    assert calls == [1] and c.updated == []                      # stopped after one, nothing tagged


def test_reset_shop_scales_back_only_what_drifted(monkeypatch):
    from runner import bench
    calls = []

    def kubectl(*args):
        calls.append(args)
        if args[2] == "get":
            return "3" if args[3] == "deployment/gateway" else str(bench.BASE_REPLICAS[args[3].split("/")[1]])
        return ""
    monkeypatch.setattr(bench.k8s, "kubectl", kubectl)
    assert bench.reset_shop(log=lambda m: None) == ["gateway 3→2"]
    assert [c for c in calls if c[2] == "scale"] == [("-n", "shop", "scale", "deployment/gateway", "--replicas=2")]


def test_wait_calm_waits_for_a_quiet_machine_and_gives_up(monkeypatch):
    from runner import bench
    loads = iter([11.3, 9.0, 5.9])
    monkeypatch.setattr(bench, "host_load", lambda: next(loads))
    monkeypatch.setattr(bench, "prometheus_ready", lambda: True)
    assert bench.wait_calm(log=lambda m: None, sleep=lambda s: None) == 5.9
    monkeypatch.setattr(bench, "host_load", lambda: 12.0)
    assert bench.wait_calm(timeout_s=0, log=lambda m: None, sleep=lambda s: None) is None


def test_port_forward_refuses_a_port_someone_else_listens_on():
    import socket
    import pytest
    from runner import k8s
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    try:
        with pytest.raises(RuntimeError, match="already in use"):
            with k8s.port_forward("pod/x", srv.getsockname()[1], 27017, "shop"):
                pass
    finally:
        srv.close()


def test_old_runs_are_not_measured_not_missed():
    rs = [dict(result("delay-catalog", "network_latency/catalog", "network_latency/catalog", True, inj=1000.0), run_id="old"),
          dict(result("delay-catalog", "network_latency/catalog", "network_latency/catalog", True, inj=9000.0), run_id="new"),
          dict(result("no-fault-false-alarm", "none/none", "none/none", True, inj=9500.0), run_id="neg")]
    calls = []
    inc = correlated(rs, since=4000.0, log=lambda *_: None,
                     run=lambda a, b, log: calls.append((a, b)) or [{"start": 9040.0, "end": 9200.0, "suspects": [["catalog", 4]], "top_service": "catalog"}])
    assert list(inc) == ["new"] and calls == [(8700.0, 9500.0)]           # old: telemetry gone; negative: nothing to detect
    rows = score(rs, inc)["rows"]
    assert rows[0]["corr_top1"] is None and rows[0]["mttd_s"] is None      # not measured, not a miss
    assert rows[1]["corr_top1"] is True and rows[1]["mttd_s"] == 40.0
    assert summarise(rows)["all"]["corr_top1"]["n"] == 1


def test_mttr_counts_only_fixes_after_a_right_diagnosis():
    done = {"outcome": "done", "ended": datetime.fromtimestamp(1200.0, timezone.utc).isoformat()}
    rows = score([result("delay-catalog", "network_latency/catalog", "cpu_saturation/catalog", False, remediation=done),
                  result("cpu-stress-gateway", "cpu_saturation/gateway", "cpu_saturation/gateway", True, remediation=done)],
                 None)["rows"]
    assert rows[0]["mttr_s"] is None and rows[0]["acted_on_wrong_diagnosis"]
    assert rows[1]["mttr_s"] == 200.0 and not rows[1]["acted_on_wrong_diagnosis"]
    sm = summarise(rows)
    assert (sm["acted_on_wrong_diagnosis"], sm["fixed_after_right_diagnosis"]) == (1, 1)


def test_a_failed_correlator_window_is_not_measured():
    rs = [dict(result("delay-catalog", "network_latency/catalog", "network_latency/catalog", True, inj=9000.0), run_id="x")]
    assert correlated(rs, since=0.0, log=lambda *_: None, run=lambda a, b, log: None) == {}


def test_versions_compare_only_the_given_scenarios():
    def r(scen, ok, pv):
        d = result(scen, "network_latency/cart", "network_latency/cart" if ok else "network_partition/cart", ok)
        d["agent"] = {"prompt_version": pv}
        return d
    sets = {"b1": [r("delay-cart", False, "p1"), r("delay-cart", False, "p1"), r("bad-deploy-catalog-errors", True, "p1")],
            "b2": [r("delay-cart", True, "p2"), r("delay-cart", False, "p2")]}
    v1, v2 = versions(sets, {"b1": "v1", "b2": "v2"}, ["delay-cart"])
    assert (v1["k"], v1["n"], v1["prompts"]) == (0, 2, ["p1"]) and (v2["k"], v2["n"]) == (1, 2)
    assert v2["per_scenario"] == {"delay-cart": [1, 2]} and v2["ci"][0] < 50 < v2["ci"][1]
