| condition (expected) | Rule-based | SSM (Mamba) | CNN (matched) | CNN (4x larger) |
|---|---|---|---|---|
| machine (machine class) | 14.2% | 70.8% | 71.7% | 76.7% |
| machine+speech@25 (machine class) | 11.7% | 72.5% | 70.0% | 80.0% |
| machine+speech@15 (machine class) | 12.5% | 75.8% | 70.8% | 83.3% |
| machine+speech@10 (machine class) | 18.3% | 70.0% | 68.3% | 75.0% |
| machine+speech@5 (machine class) | 8.3% | 62.5% | 55.8% | 65.8% |
| machine+speech@0 (machine class) | 6.7% | 50.8% | 51.7% | 62.5% |
| machine+human@10 (machine class) | 12.5% | 73.3% | 57.5% | 66.7% |
| machine+ambient@10 (machine class) | 10.0% | 62.5% | 66.7% | 72.5% |
| speech (no machine) | 92.5% | 100.0% | 100.0% | 100.0% |
| human (no machine) | 77.5% | 97.5% | 98.3% | 98.3% |
| ambient (no machine) | 82.5% | 95.8% | 90.8% | 95.0% |
| foreign (no machine) | 82.5% | 90.8% | 85.8% | 94.2% |
| silence (no machine) | 100.0% | 100.0% | 100.0% | 100.0% |
| speech+ambient (no machine) | 85.8% | 100.0% | 99.2% | 100.0% |
| speech+human (no machine) | 71.7% | 100.0% | 99.2% | 100.0% |

| summary | Rule-based | SSM (Mamba) | CNN (matched) | CNN (4x larger) |
|---|---|---|---|---|
| machine alone: exact class | 14.2% | 70.8% | 71.7% | 76.7% |
| machine + voices/noise: exact class (mean) | 11.4% | 66.8% | 63.0% | 72.3% |
| machine + speech: exact class (mean) | 11.5% | 66.3% | 63.3% | 73.3% |
| false activation on non-machine sounds | 15.4% | 2.3% | 3.8% | 1.8% |
| fault recall (machine alone) | 8.3% | 76.7% | 73.3% | 78.3% |
| false fault alarm (normal machine) | 28.3% | 20.0% | 16.7% | 13.3% |
| machine type correct | 22.3% | 78.5% | 79.4% | 84.4% |
| params | 0 | 13721 | 13847 | 65769 |
| ms per window (this PC) | 0.03 | 5.97 | 0.12 | 0.17 |