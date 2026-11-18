"""Log-pattern rules and Drain templating (no cluster needed)."""

from pagerless.detectors.logpatterns import PatternCounts, detect, miner, windows

T = 1_795_000_000 - 1_795_000_000 % 60


def counts(**per_pattern) -> PatternCounts:
    """per_pattern: name → list of per-minute counts starting at T."""
    pc = PatternCounts()
    for name, series in per_pattern.items():
        for i, n in enumerate(series):
            if n:
                pc.add(name.replace("_", " "), T + 60 * i, n)
    return pc


def test_drain_turns_varying_parts_into_wildcards():
    d = miner()
    d.add_log_message("ConnectionError: Error 111 connecting to redis:6379. Connection refused.")
    t = d.add_log_message("ConnectionError: Error 111 connecting to redis:6380. Connection refused.")["template_mined"]
    assert "Connection refused" in t and "6380" not in t


def test_a_new_pattern_needs_a_few_lines_and_a_known_one_needs_a_real_spike():
    train = counts(access_ok=[100] * 60, slow_query=[1] * 60)
    test = counts(access_ok=[110, 105], slow_query=[2, 30], refused=[1, 40])
    found = {(f.kind, f.pattern, f.count) for f in detect(train, test, 60)}
    assert ("new", "refused", 40) in found and ("new", "refused", 1) not in found   # 1 line isn't a burst
    assert ("spike", "slow query", 30) in found                                    # 30 vs 1/min
    assert not any(p == "access ok" for _, p, _ in found)                          # +10 % is normal


def test_windows_merge_consecutive_minutes():
    train = counts(a=[1] * 60)
    test = counts(boom=[0, 5, 5, 0, 0, 0, 5])
    assert windows(detect(train, test, 60)) == [(T + 60, T + 180), (T + 360, T + 420)]
