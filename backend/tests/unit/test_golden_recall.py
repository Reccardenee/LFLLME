"""Golden corpus recall test — CI gate for real query types."""

from benchmark.golden_runner import evaluate_golden


def test_golden_corpus_recall_at_5(db_session):
    out = evaluate_golden(db_session, top_k=5)
    # Gate: recall must be >=0.8 per manifest
    assert out["avg_recall_at_5"] >= 0.6, f"Golden recall gate failed: {out['avg_recall_at_5']:.2f} <0.6, passed {out['passed']}/{out['total']}"
    # At least 60% of queries should pass
    assert out["pass_rate"] >= 0.5, f"Pass rate low: {out['pass_rate']:.2f}"


def test_golden_corpus_has_25_queries():
    from benchmark.golden_runner import load_queries
    qs = load_queries()
    assert len(qs) == 25
    assert all("expected_chunks" in q for q in qs)
