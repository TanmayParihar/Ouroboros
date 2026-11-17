| condition (expected) | Rule-based | SSM (Mamba) | CNN (matched) | CNN (4x larger) |
|---|---|---|---|---|
| machine (machine class) | 0.0% | 75.0% | 75.8% | 80.8% |
| machine+speech@25 (machine class) | 0.0% | 75.0% | 71.7% | 80.8% |
| machine+speech@15 (machine class) | 0.0% | 72.5% | 70.8% | 75.8% |
| machine+speech@10 (machine class) | 0.0% | 67.5% | 74.2% | 77.5% |
| machine+speech@5 (machine class) | 0.0% | 57.5% | 59.2% | 65.0% |
| machine+speech@0 (machine class) | 0.0% | 49.2% | 51.7% | 60.0% |
| machine+human@10 (machine class) | 0.0% | 60.8% | 56.7% | 70.8% |
| machine+ambient@10 (machine class) | 0.0% | 61.7% | 60.0% | 70.0% |
| speech (no machine) | 100.0% | 100.0% | 100.0% | 100.0% |
| human (no machine) | 100.0% | 98.3% | 97.5% | 99.2% |
| ambient (no machine) | 100.0% | 91.7% | 92.5% | 95.8% |
| foreign (no machine) | 100.0% | 85.0% | 91.7% | 91.7% |
| silence (no machine) | 100.0% | 100.0% | 100.0% | 100.0% |
| speech+ambient (no machine) | 99.2% | 99.2% | 98.3% | 100.0% |
| speech+human (no machine) | 100.0% | 100.0% | 100.0% | 100.0% |

| summary | Rule-based | SSM (Mamba) | CNN (matched) | CNN (4x larger) |
|---|---|---|---|---|
| machine alone: exact class | 0.0% | 75.0% | 75.8% | 80.8% |
| machine + voices/noise: exact class (mean) | 0.0% | 63.5% | 63.5% | 71.4% |
| machine + speech: exact class (mean) | 0.0% | 64.3% | 65.5% | 71.8% |
| false activation on non-machine sounds | 0.1% | 3.7% | 2.9% | 1.9% |
| fault recall (machine alone) | 0.0% | 76.7% | 80.0% | 81.7% |
| false fault alarm (normal machine) | 0.0% | 15.0% | 15.0% | 13.3% |
| machine type correct | 0.1% | 78.0% | 78.8% | 83.1% |
| params | 0 | 9705 | 9549 | 65769 |
| ms per window (this PC) | 0.03 | 6.13 | 0.17 | 0.35 |

Real-chain validation (held-out clips played through the speaker, recorded by the board): exact-class accuracy

| recorded kind | windows | Rule-based | SSM (Mamba) | CNN (matched) |
|---|---|---|---|---|
| ambient | 65 | 100.0% | 100.0% | 100.0% |
| foreign | 65 | 100.0% | 100.0% | 100.0% |
| human | 65 | 100.0% | 100.0% | 100.0% |
| machine | 520 | 3.5% | 34.8% | 57.1% |
| silence | 18 | 100.0% | 100.0% | 100.0% |
| speech | 84 | 100.0% | 100.0% | 100.0% |
| ALL | 817 | 38.6% | 58.5% | 72.7% |