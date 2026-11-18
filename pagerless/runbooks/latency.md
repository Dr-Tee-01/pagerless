# Requests are slow

## Find where the time goes
Compare p95 per service (`http_request_duration_seconds_bucket` by app). If gateway, cart and catalog are all slow, look at the deepest service in the chain first: cart and gateway wait for catalog. A trace of a slow request shows the span with the most self time, i.e. where time is actually spent.

## Slow but successful vs failing
If calls are slow but still return 200, something adds delay: a slow network path, CPU starvation (throttling), a slow database, or garbage collection. If calls time out and fail, a path may be cut or a dependency down. Check `container_cpu_cfs_throttled_periods_total` with rate() for throttling; raw counters only grow and mean nothing on their own.

## Database spans
pymongo and Redis spans appear as children of the service span. Slow database spans with a healthy database (normal CPU, no errors in its own logs) usually mean the network around the caller is slow, not the database itself.
