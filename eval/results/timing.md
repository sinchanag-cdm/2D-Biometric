# FaceVault Timing Evaluation

- **Mode:** Stub Mode (with real crypto & OTP)
- **OS:** Windows 11
- **CPU:** Intel64 Family 6 Model 170 Stepping 4, GenuineIntel (18 logical cores)
- **RAM:** 15.4 GB
- **Python:** 3.13.9

| Stage | Cold (ms) | Warm Mean (ms) | Median (ms) | Min (ms) | Max (ms) | StdDev (ms) | Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| Face detection (stub) | 2.33 | 0.12 | 0.11 | 0.11 | 0.16 | 0.02 | Simulated stub |
| Embedding generation (stub) | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | Simulated stub |
| Matching (stub) | 0.02 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | Cosine check |
| Key reconstruction (stub) | 0.12 | 0.03 | 0.03 | 0.03 | 0.04 | 0.00 | SHA-256 stub |
| Liveness (user-dependent, stub) | 0.14 | 0.04 | 0.03 | 0.03 | 0.05 | 0.00 | Single frame update |
| File lock (100 KB) | 36.66 | 19.86 | 19.93 | 16.37 | 21.63 | 1.64 | AES-256-GCM + verify |
| File unlock (100 KB) | 4.38 | 3.84 | 3.67 | 3.51 | 4.72 | 0.39 | AES-256-GCM |
| File lock (5 MB) | 84.58 | 60.74 | 60.49 | 57.41 | 64.65 | 2.54 | AES-256-GCM + verify |
| File unlock (5 MB) | 27.62 | 29.69 | 28.78 | 26.94 | 37.62 | 3.24 | AES-256-GCM |
| File lock (50 MB) | 429.90 | 363.05 | 361.50 | 350.34 | 377.85 | 8.10 | AES-256-GCM + verify |
| File unlock (50 MB) | 189.28 | 232.26 | 218.36 | 212.57 | 353.09 | 42.74 | AES-256-GCM |
| HOTP generate | 0.02 | 0.02 | 0.01 | 0.01 | 0.02 | 0.00 | HMAC-SHA1 |
| HOTP verify | 0.05 | 0.03 | 0.03 | 0.02 | 0.03 | 0.00 | Window=3 |
| TOTP generate | 0.03 | 0.02 | 0.02 | 0.01 | 0.06 | 0.02 | HMAC-SHA1 |
| TOTP verify | 0.04 | 0.02 | 0.02 | 0.02 | 0.02 | 0.00 | Window=1 |
