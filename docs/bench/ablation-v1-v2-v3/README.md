# Ablation: v1 → v2 → v3

Same 4 scenarios for every version: delay-cart, partition-cart-catalog, partition-cart-redis, partition-catalog-mongo.

| version | prompt | right | 95 % interval |
|---|---|---|---|
| v1 | f281f78cffa2 | 6/12 = **50 %** | 25–75 % |
| v2 | 7873b4cb32ab | 8/12 = **67 %** | 39–86 % |
| v3 | 85b74f3ac2c4 | 5/8 = **62 %** | 31–86 % |

![versions](versions.png)
![per scenario](per-scenario.png)

| scenario | v1 | v2 | v3 |
|---|---|---|---|
| delay-cart | 0/3 | 3/3 | 1/2 |
| partition-cart-catalog | 1/3 | 0/3 | 0/2 |
| partition-cart-redis | 3/3 | 2/3 | 2/2 |
| partition-catalog-mongo | 2/3 | 3/3 | 2/2 |
