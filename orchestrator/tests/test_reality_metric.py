
def test_reality_metric_calculation():
    from orchestrator.observability.metrics import MetricsCollector
    import os
    test_path = "/tmp/test_reality_metrics.json"
    if os.path.exists(test_path): os.remove(test_path)
    
    collector = MetricsCollector(metrics_path=test_path)
    
    # Task 1: Verified success
    collector.start_task("T1")
    collector.end_task("T1", "complete", reality_verified=True)
    
    # Task 2: Verified failure
    collector.start_task("T2")
    collector.end_task("T2", "blocked", reality_verified=False)
    
    # Task 3: No verification (should be ignored in calculation)
    collector.start_task("T3")
    collector.end_task("T3", "complete")
    
    summary = collector.get_summary()
    # Reality metric should be 50.0 (1 success out of 2 verified tasks)
    assert summary.reality_metric == 50.0
    
    if os.path.exists(test_path): os.remove(test_path)
