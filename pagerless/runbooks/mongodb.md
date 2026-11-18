# MongoDB (products, orders, payments, notifications)

## Who uses it
catalog reads products (db shop); orders, payment and notifier each have their own database. MongoDB runs as StatefulSet mongo (one pod). Clients use a 2 s server selection timeout, so an unreachable database turns into a fast 503 ("database unavailable") rather than a hang.

## Symptoms
catalog ERROR logs with ServerSelectionTimeoutError or NetworkTimeout, catalog /ready failing, and catalog pods turning not-ready. pymongo spans in traces show the failing call.

## Database or path?
If mongo-0 is Running and ready, with normal CPU and its own logs quiet, but catalog can't reach it, the network path between them is the problem. If mongo-0 itself is restarting or out of memory, fix the database first.
