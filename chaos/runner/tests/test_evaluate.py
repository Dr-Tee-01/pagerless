from runner.evaluate import EVAL_SET, grade, plan
from runner.scenarios import SCENARIOS


def test_plan_covers_every_scenario_each_round_and_is_reproducible():
    p = plan(12, seed=1)
    assert sorted(p[:6]) == sorted(EVAL_SET) and sorted(p[6:]) == sorted(EVAL_SET)
    assert p == plan(12, seed=1) and len(plan(10, seed=2)) == 10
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
