"""Drop-in replacement for dev/collector/sync_metrics_collector.py (task 2).

Upstream hardcodes PROMETHEUS_URL = http://10.77.110.144:9090 (authors' lab) and has no timeout,
so any import/use hangs on our machine. This module keeps the same function names/return values
but talks to the local tiup-playground Prometheus with a timeout, and adds correctly-labelled
freshness statistics.

Note on the upstream metric: test_*.py print "Sync LATENCY" = (Prometheus sample timestamp at end)
- (Prometheus sample timestamp at start) of `tiflash_syncing_data_freshness_count`, i.e. simply
the wall-clock length of the run, NOT a freshness/sync latency. We record it under the honest
label `upstream_sync_latency_wallclock_s`.
"""
import time
import requests

PROMETHEUS_URL = "http://127.0.0.1:9090"
TIMEOUT = 5


def _query(q, t=None):
    params = {"query": q}
    if t is not None:
        params["time"] = t
    try:
        r = requests.get(PROMETHEUS_URL + "/api/v1/query", params=params, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()["data"]["result"]
    except Exception as e:  # never hang / crash the benchmark on monitoring problems
        print(f"[prom] query failed: {q}: {e}")
        return []


def direct_get_tiflash_syncing_data_freshness_count():
    """Same contract as upstream: (sample_unix_ts, count_string) of the first series."""
    res = _query("tiflash_syncing_data_freshness_count")
    if res:
        return res[0]["value"][0], res[0]["value"][1]
    return time.time(), "nan"


def get_tiflash_syncing_data_freshness_count():
    ts, v = direct_get_tiflash_syncing_data_freshness_count()
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(int(float(ts)))), v


def _scalar(q, t):
    res = _query(q, t)
    try:
        return float(res[0]["value"][1])
    except Exception:
        return float("nan")


def histogram_stats(metric, t_start, t_end):
    """mean / p50 / p95 / p99 of a Prometheus histogram over [t_start, t_end] (unix seconds)."""
    w = max(int(round(t_end - t_start)), 15)
    out = {}
    out["mean"] = _scalar(f"sum(increase({metric}_sum[{w}s])) / sum(increase({metric}_count[{w}s]))", t_end)
    out["count"] = _scalar(f"sum(increase({metric}_count[{w}s]))", t_end)
    for q in (0.5, 0.95, 0.99):
        out[f"p{int(q * 100)}"] = _scalar(
            f"histogram_quantile({q}, sum(rate({metric}_bucket[{w}s])) by (le))", t_end)
    return out


def freshness_report(t_start, t_end):
    return {
        # TiFlash's own freshness histogram (seconds between data write and its visibility in TiFlash
        # as seen by learner reads)
        "tiflash_syncing_data_freshness_s": histogram_stats("tiflash_syncing_data_freshness", t_start, t_end),
        # time TiFlash reads had to wait for the replica to catch up (raft wait-index) = sync overhead
        "tiflash_raft_wait_index_duration_s": histogram_stats("tiflash_raft_wait_index_duration_seconds", t_start, t_end),
        "tiflash_raft_read_index_duration_s": histogram_stats("tiflash_raft_read_index_duration_seconds", t_start, t_end),
        "upstream_sync_latency_wallclock_s": t_end - t_start,
    }
