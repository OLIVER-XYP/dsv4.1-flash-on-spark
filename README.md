# DeepSeek-V4.1-Flash on four DGX Spark systems

A four-node TensorFold deployment for the NVIDIA NVFP4 checkpoint, with TP4 over a switchless ConnectX-7 RoCE ring, DSpark, and SSD-backed Engram. This project extends the [MiaAI-Lab four-Spark recipe](https://github.com/MiaAI-Lab/DeepSeek-V4.1-Flash-1017-4x-DGX-Sparks-TensorFold).

**徐云鹏 (Yunpeng Xu) · 深圳河套学院 (Shenzhen Loop Area Institute)**

## Results

We ran the same 3,600-second AgentX Weka 256K workload against the pinned MiaAI upstream engine and our optimized deployment. C8 represents eight configured agents. Agent branches can raise the number of in-flight HTTP requests above eight. The report also records earlier AgentX runs, the 128K cold-prefill experiments, and the independent Mooncake and 1M tests. [HTML report](docs/report.html) · [Aggregate JSON](results/matched-20261210.json)

The first-quadrant chart uses output tok/s per Spark on Y and `1 / P90(end-to-end request seconds / output tokens)` on X. The second chart uses mean request-level `1 / ITL` on X and cluster output tok/s on Y. Both charts include an explicit workload and units. See [metrics and evidence](docs/reproduce.md#read-the-results).

<!-- matched-replay-table:start -->
<!-- matched-replay-table:end -->

## Reproduce the deployment and the benchmark

- Follow the [four-node setup and replay instructions](docs/reproduce.md). They cover the pinned weights, RoCE topology, the comparator build, runtime assembly and the replay order.
- [`config/pins.env.example`](config/pins.env.example) records the input revisions. The shared launcher is a patch against the pinned MiaAI recipe.
- [`patches/tensorfold-lab.patch`](patches/tensorfold-lab.patch) is the recovered development source on the TensorFold engine and MiaAI patch series. [`tools/prepare-source.sh`](tools/prepare-source.sh) recreates the tree. See the [source and binary provenance](docs/reproduce.md#source-and-binary-provenance) for differences between the recovered development tree and the measured runtime.

## Credits and license

We thank MiaAI-Lab, Ash Hart and the TensorFold contributors for the upstream engine, CUDA kernels, four-Spark deployment, NVIDIA NVFP4 support and publication of the reference recipe. NVIDIA provides the GB10 platform and NVFP4 checkpoint. SemiAnalysis and NVIDIA maintain the AgentX harness and SemiAnalysis provides the Weka trace workload. See [NOTICE](NOTICE), the [upstream credits](licenses/MiaAI-CREDITS.md) and [third-party notices](licenses/TensorFold-THIRD_PARTY_NOTICES.md).
