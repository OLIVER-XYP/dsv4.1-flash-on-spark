# DeepSeek-V4.1-Flash on four DGX Spark systems

A four-node TensorFold deployment for the NVIDIA NVFP4 checkpoint, with TP4 over a switchless ConnectX-7 RoCE ring, DSpark, and SSD-backed Engram. This project extends the [MiaAI-Lab four-Spark recipe](https://github.com/MiaAI-Lab/DeepSeek-V4.1-Flash-1017-4x-DGX-Sparks-TensorFold).

## Results

We replayed the same AgentX Weka 256K scenario for 3,600 seconds per arm at C8 and C16. Both arms used the pinned NVIDIA checkpoint, sampling settings, and an identical startup and warmup procedure with fresh KV. C is the number of configured agents. Branches can add in-flight HTTP requests. [HTML report](docs/report.html) · [Aggregate JSON](results/matched-20261210.json) · [Build receipts](results/matched-builds.json)

The first-quadrant chart uses output tok/s per Spark on Y and `1 / P90(end-to-end request seconds / output tokens)` on X. The second chart uses mean request-level `1 / ITL` on X and cluster output tok/s on Y. Both charts include an explicit workload and units. See [metrics and evidence](docs/reproduce.md#read-the-results).

<!-- matched-replay-table:start -->

| Configuration | Agents | HTTP in-flight mean | AIPerf output tok/s | Request-span tok/s | E2E P90 tok/s/user | Mean decode tok/s/user | TTFT P99 (s) | ITL P99 (ms) | Grace timed out |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| MiaAI upstream | 8 | 7.85 | 102.19 | 102.19 | 5.81 | 14.04 | 34.45 | 226.77 | No |
| Optimized | 8 | 6.12 | 87.64 | 106.14 | 6.94 | 14.88 | 28.06 | 208.48 | Yes |
| MiaAI upstream | 16 | 17.53 | 114.98 | 114.98 | 1.93 | 7.94 | 86.09 | 360.10 | No |
| Optimized | 16 | 17.59 | 118.89 | 118.89 | 2.14 | 7.92 | 66.10 | 320.73 | No |

<!-- matched-replay-table:end -->

AIPerf throughput uses its full profiling window, including any grace-period wait after the final response. The request-span column uses the same output tokens over the time from the first profiling request to the last response. Read the report for the denominator and completion counters for each arm.

At C16, the optimized build delivered 3.4% more output tokens per second and 23.2% lower P99 time to first token. At C8, P99 time to first token fell 18.6%. The optimized C8 replay reached its grace limit after all issued HTTP requests finished. It recorded 87.64 tok/s in the AIPerf export and 106.14 tok/s over the request span.

![AgentX interactivity versus output throughput per GB10](docs/figures/agentx-interactivity.png)

The December 8 report compared two earlier local TensorFold builds. Their same-denominator results show 81.56 → 107.56 output tok/s for the full run, 42.10 → 22.23 s TTFT P99 and 175.09 → 211.04 ms ITL P99. The December 10 comparison uses a rebuilt upstream MiaAI engine as its reference.

The report includes the earlier Weka runs, 128K cold prefill and 90-second output baselines, Mooncake SSD measurements and 1M admission tests. It lists publicly reported four-Spark vLLM and Pico runs with their respective workloads and weight formats. The December 10 matched experiment caps the trace context at 256K and runs with SSD KV offload disabled. The historical [Weka 1M receipts](results/history/weka-1m.json) include a one-hour C8 run with 375 requests and a largest observed input of 500,944 tokens.

## ARM64 application image

The [Docker Hub application package](https://hub.docker.com/r/xxx2c/dsv4.1-flash-on-spark) contains the TensorFold engine, lane tool, rank-cache tool and grammar library, plus their checksums and distribution notices. Assemble the runtime locally with NVIDIA PyTorch, the site NCCL library and separately downloaded model assets.

```bash
docker pull --platform linux/arm64 docker.io/xxx2c/dsv4.1-flash-on-spark@sha256:a031787c84d25a33aea90d7cd9fa25a4681e1d39fb2c0b967e5a5ae83dfddd1d
```

## Reproduce the deployment and the benchmark

- Follow the [four-node setup and replay instructions](docs/reproduce.md). They cover the pinned weights, RoCE topology, the comparator build, runtime assembly and the replay order.
- [`config/pins.env.example`](config/pins.env.example) records the input revisions. The shared launcher is a patch against the pinned MiaAI recipe.
- [`patches/tensorfold-lab.patch`](patches/tensorfold-lab.patch) is the recovered development source on the TensorFold engine and MiaAI patch series. [`tools/prepare-source.sh`](tools/prepare-source.sh) recreates the tree. See the [source and binary provenance](docs/reproduce.md#source-and-binary-provenance) for differences between the recovered development tree and the measured runtime.
- The historical SSD tests use the repository's Mooncake bridge and a local Mooncake SDK on each Spark. [Reproduce the SSD KV path](docs/ssd-kv.md).

## Credits and license

We thank MiaAI-Lab, Ash Hart and the TensorFold contributors for the upstream engine, CUDA kernels, four-Spark deployment, NVIDIA NVFP4 support and publication of the reference recipe. NVIDIA provides the GB10 platform and NVFP4 checkpoint. SemiAnalysis and NVIDIA maintain the AgentX harness and SemiAnalysis provides the Weka trace workload. See [NOTICE](NOTICE), the [upstream credits](licenses/MiaAI-CREDITS.md) and [third-party notices](licenses/TensorFold-THIRD_PARTY_NOTICES.md).
