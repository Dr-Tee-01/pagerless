"""The answer key: ground-truth records in MongoDB (database `sre_bench`, collection `ground_truth`).

The cluster's MongoDB is reached through a temporary `kubectl port-forward` (local port 27018,
so it never clashes with the Compose MongoDB on 27017 used by the service tests). Credentials come
from the `mongo-credentials` Secret, read at runtime and never printed.

IMPORTANT: this is the exam's answer key. The Pagerless agent (Phase 4) must never get access to
the `sre_bench` database; it will use a separate MongoDB user without these permissions.
"""

from contextlib import contextmanager
from urllib.parse import quote_plus

from pymongo import ASCENDING, DESCENDING, MongoClient

from runner import k8s

LOCAL_PORT = 27018


@contextmanager
def ground_truth_collection():
    user = k8s.secret_value("shop", "mongo-credentials", "username")
    password = k8s.secret_value("shop", "mongo-credentials", "password")
    with k8s.port_forward("pod/mongo-0", LOCAL_PORT, 27017, "shop"):
        uri = f"mongodb://{quote_plus(user)}:{quote_plus(password)}@127.0.0.1:{LOCAL_PORT}/?authSource=admin&directConnection=true"
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        try:
            collection = client["sre_bench"]["ground_truth"]
            collection.create_index([("run_id", ASCENDING)], unique=True)
            collection.create_index([("timeline.injected_at", DESCENDING)])
            yield collection
        finally:
            client.close()
