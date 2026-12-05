# Ablation: v1 → v2

Same 7 scenarios for every version: cpu-stress-gateway, delay-cart, delay-catalog, delay-catalog-after-cart-restart, partition-cart-catalog, partition-cart-redis, partition-catalog-mongo.

| version | prompt | right | 95 % interval |
|---|---|---|---|
| v1 | f281f78cffa2 | 9/21 = **43 %** | 24–63 % |
| v2 | 7873b4cb32ab | 14/21 = **67 %** | 45–83 % |

![versions](versions.png)
![per scenario](per-scenario.png)

| scenario | v1 | v2 |
|---|---|---|
| cpu-stress-gateway | 1/3 | 2/3 |
| delay-cart | 0/3 | 3/3 |
| delay-catalog | 1/3 | 1/3 |
| delay-catalog-after-cart-restart | 1/3 | 3/3 |
| partition-cart-catalog | 1/3 | 0/3 |
| partition-cart-redis | 3/3 | 2/3 |
| partition-catalog-mongo | 2/3 | 3/3 |
