| condition (expected) | Rule-based | SSM (Mamba) | CNN (matched) | CNN (4x larger) |
|---|---|---|---|---|
| machine (machine class) | 17.5% | 75.0% | 75.8% | 85.0% |
| machine+speech@25 (machine class) | 17.5% | 74.2% | 68.3% | 80.8% |
| machine+speech@15 (machine class) | 18.3% | 71.7% | 70.0% | 70.8% |
| machine+speech@10 (machine class) | 20.0% | 67.5% | 67.5% | 77.5% |
| machine+speech@5 (machine class) | 15.8% | 67.5% | 65.8% | 72.5% |
| machine+speech@0 (machine class) | 11.7% | 47.5% | 48.3% | 61.7% |
| machine+human@10 (machine class) | 22.5% | 65.8% | 65.0% | 70.8% |
| machine+ambient@10 (machine class) | 19.2% | 62.5% | 64.2% | 69.2% |
| speech (no machine) | 14.2% | 100.0% | 100.0% | 100.0% |
| human (no machine) | 12.5% | 100.0% | 99.2% | 100.0% |
| ambient (no machine) | 29.2% | 94.2% | 95.8% | 98.3% |
| foreign (no machine) | 25.0% | 81.7% | 85.8% | 88.3% |
| silence (no machine) | 2.5% | 100.0% | 100.0% | 100.0% |
| speech+ambient (no machine) | 23.3% | 96.7% | 98.3% | 99.2% |
| speech+human (no machine) | 6.7% | 99.2% | 100.0% | 100.0% |

| summary | Rule-based | SSM (Mamba) | CNN (matched) | CNN (4x larger) |
|---|---|---|---|---|
| machine alone: exact class | 17.5% | 75.0% | 75.8% | 85.0% |
| machine + voices/noise: exact class (mean) | 17.9% | 65.2% | 64.2% | 71.9% |
| machine + speech: exact class (mean) | 16.7% | 65.7% | 64.0% | 72.7% |
| false activation on non-machine sounds | 83.8% | 4.0% | 3.0% | 2.0% |
| fault recall (machine alone) | 1.7% | 71.7% | 70.0% | 81.7% |
| false fault alarm (normal machine) | 18.3% | 15.0% | 11.7% | 6.7% |
| machine type correct | 34.4% | 78.8% | 77.8% | 84.7% |
| params | 0 | 9705 | 9549 | 65769 |
| ms per window (this PC) | 0.04 | 4.62 | 0.14 | 0.23 |