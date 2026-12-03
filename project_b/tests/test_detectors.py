"""Fast checks that every injected problem is caught by its winning detector, and clean data stays quiet."""
import pytest

from project_b import injector
from project_b.detectors import rules, stats
from project_b.schema import load_raw, make_batches, natural_issue_mask, split_reference_and_test, to_typed


@pytest.fixture(scope="module")
def env():
    df = to_typed(load_raw())
    ref, test = split_reference_and_test(df)
    ref = ref.sample(40000, random_state=0).reset_index(drop=True)
    clean = test[~natural_issue_mask(test)].reset_index(drop=True)
    batch = make_batches(clean, 2000, 1, seed=1)[0]
    return ref, batch, rules.build(ref), stats.build(stats.Profile(ref))


WINNER = {"a": "rule", "b": "rule", "c": "rule", "d": "rule", "e": "rule", "f": "rule",
          "g": "stat", "h": "rule", "i": "rule", "j": "rule", "k": "stat", "l": "stat"}


@pytest.mark.parametrize("problem", list(injector.PROBLEMS))
def test_injected_problem_is_detected(env, problem):
    ref, batch, R, S = env
    bad, truth = injector.inject(batch, problem, rate=0.02, seed=3, reference=ref)
    det = (R if WINNER[problem] == "rule" else S)[problem]
    alerts = [a for a in det(bad) if a.problem == problem]
    assert alerts, f"{problem} not detected"
    if not truth["rows"] or problem in injector.BATCH_LEVEL:
        return
    flagged = {r for a in alerts for r in a.rows}
    if "pairs" in truth:
        caught = sum(bool(flagged & set(p)) for p in truth["pairs"]) / len(truth["pairs"])
    else:
        caught = len(flagged & set(truth["rows"])) / len(truth["rows"])
    assert caught >= 0.9


@pytest.mark.parametrize("problem", [p for p, f in WINNER.items() if f == "rule" and p not in "fj"])
def test_hard_rules_silent_on_clean_batch(env, problem):
    ref, batch, R, S = env
    assert not R[problem](batch)


def test_injector_is_reproducible(env):
    ref, batch, *_ = env
    a, ta = injector.inject(batch, "d", rate=0.02, seed=9)
    b, tb = injector.inject(batch, "d", rate=0.02, seed=9)
    assert ta["rows"] == tb["rows"] and a.equals(b)
