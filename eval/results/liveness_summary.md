## Liveness trial results

| Attempt type | Attempts | Accepted | Rejected |
|---|---|---|---|
| Real person | 18 | 14 | 4 |
| Printed / phone photo | 6 | 0 | 6 |
| Replayed video | 4 | 1 | 3 |

- **BPCER** (real person wrongly rejected): 4/18 = 22.2%
- **APCER** (attack wrongly accepted): 1/10 = 10.0%

### Why attempts were rejected

| Reason | Real | Attack |
|---|---|---|
| timeout | 0 | 6 |
| wrong_action | 2 | 3 |
| not_neutral | 2 | 0 |

### Actions in real attempts

| Action | Asked | In a passed attempt |
|---|---|---|
| blink | 8 | 8 |
| look_down | 9 | 5 |
| look_up | 3 | 3 |
| open_mouth | 9 | 7 |
| turn_left | 9 | 7 |
| turn_right | 5 | 3 |

