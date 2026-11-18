# Gateway returns 5xx

## What the gateway's status codes mean
502 = an upstream couldn't be reached at all (connection refused, DNS failure). 503 = the upstream answered "unavailable" (its own dependency is down) and the gateway passes it through. 504 = the upstream was reached but didn't answer within 3 s. The gateway itself rarely fails: its errors almost always come from catalog, cart or orders.

## First checks
Split the 5xx by route and status (`http_requests_total` by route, status) and by upstream (`upstream_requests_total` by upstream, outcome). One upstream with errors points at that service or its dependencies. Then read that service's ERROR logs and a failing trace: the deepest failing span shows where the request broke.

## Rate limiter
The gateway keeps rate-limit buckets in Redis. If Redis is unreachable it fails OPEN (allows requests) and logs "rate limiter unavailable"; customers are not affected by that alone, but it is a strong hint that Redis or the path to it has a problem.
