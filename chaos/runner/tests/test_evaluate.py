from runner.evaluate import EVAL_SET, grade, plan
from runner.scenarios import SCENARIOS


def test_plan_covers_every_scenario_each_round_and_is_reproducible():
    n = len(EVAL_SET)
    p = plan(2 * n, seed=1)
    assert sorted(p[:n]) == sorted(EVAL_SET) and sorted(p[n:]) == sorted(EVAL_SET)
    assert p == plan(2 * n, seed=1) and len(plan(10, seed=2)) == 10
    assert set(EVAL_SET) <= set(SCENARIOS)


def test_grade_compares_both_vocabulary_fields():
    truth = {"fault_type": "network_partition", "root_cause_service": "catalog"}
    assert grade(truth, {"fault_type": "network_partition", "root_cause_service": "catalog"})["both"]
    g = grade(truth, {"fault_type": "network_latency", "root_cause_service": "catalog"})
    assert (g["fault_type"], g["root_cause_service"], g["both"]) == (False, True, False)
    assert grade(truth, None) == {"fault_type": False, "root_cause_service": False, "both": False}


def test_code_version_names_the_commit():
    from runner.evaluate import code_version
    v = code_version()
    assert len(v["commit"]) == 12 and isinstance(v["dirty"], bool)


def test_summary_reports_runs_that_never_ran():
    from runner.evaluate import print_summary
    ok = {"scenario": "delay-catalog", "grade": {"fault_type": True, "root_cause_service": True, "both": True},
          "agent": {"input_tokens": 100, "error": None}, "timing": {"answered_after_injection_s": 80.0}}
    lines = []
    print_summary([ok, {"scenario": "bad-deploy-catalog-crash", "error": "catalog is not on pagerless/catalog:0.10"}],
                  log=lines.append)
    text = "\n".join(lines)
    assert "over 1 runs" in text and "not run (not counted): bad-deploy-catalog-crash" in text


def test_detector_grading_counts_precision_recall_and_time_to_detect():
    from runner.detect_eval import grade
    truths = [{"run_id": "a", "scenario": "delay-catalog", "fault_type": "network_latency", "start": 1000, "end": 1420},
              {"run_id": "b", "scenario": "pod-kill-cart", "fault_type": "pod_crash", "start": 5000, "end": 5200}]
    alerts = [[1030, 1300], [3000, 3060]]                 # one during fault a, one false alarm
    g = grade(alerts, truths)
    assert (g["precision"], g["recall"], g["mttd_median_s"]) == (0.5, 0.5, 30)
    assert g["recall_by_type"] == {"network_latency": "1/1", "pod_crash": "0/1"} and g["missed"] == ["pod-kill-cart"]


def test_incident_grading():
    from runner.detect_eval import grade_incidents
    truths = [{"run_id": "a", "start": 100, "end": 400, "root_cause_service": "catalog"},
              {"run_id": "b", "start": 1000, "end": 1300, "root_cause_service": "cart"}]
    incidents = [{"start": 120, "end": 380, "alerts": 30, "top_service": "catalog"},
                 {"start": 1010, "end": 1100, "alerts": 20, "top_service": "gateway"},
                 {"start": 1150, "end": 1200, "alerts": 5, "top_service": "cart"},
                 {"start": 5000, "end": 5100, "alerts": 3, "top_service": "cart"}]
    g = grade_incidents(incidents, truths)
    assert (g["detected"], g["split"], g["false_incidents"], g["top_suspect_right"]) == (2, 1, 1, 1)
