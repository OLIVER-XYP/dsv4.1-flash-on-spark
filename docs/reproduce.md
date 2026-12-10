# Reproduce the four-Spark comparison

**徐云鹏 (Yunpeng Xu) · 深圳河套学院 (Shenzhen Loop Area Institute)**

## Prepare the nodes

Use four NVIDIA DGX Spark GB10 systems and a switchless ConnectX-7 loop. Number the NCCL ranks in physical ring order, let the pinned recipe derive the engine’s 2D layout, and verify both neighboring links and a common Ethernet MTU on every rank. The measured Ethernet MTU was 9000. Configure key-based SSH from the head to the three followers and verify `/dev/infiniband`, Docker GPU access, uniform CUDA compatibility and a healthy local NVMe. Use a dedicated cluster or a maintenance window. The replay wrapper binds its model server to `127.0.0.1:18095` and starts and stops only the configured benchmark container group.

Get the upstream launcher and adapt its site example to your nodes.

```bash
./tools/prepare-launcher.sh /opt/spark-bench/miaai-launcher
cd /opt/spark-bench/miaai-launcher
cp scripts/local.sh.example scripts/local.sh
```

Set `HF_CACHE` to the absolute path containing the model’s Hub cache, generated NVFP4 serving assets, and the GB10 kernel kit. The measured launcher binds the path locally on every host. Place the weight files, rank cache, and matching local Engram mount on every Spark before launching. To prepare the model, kit, and rank cache, follow the [pinned upstream prerequisites and preparation recipe](https://github.com/MiaAI-Lab/DeepSeek-V4.1-Flash-1017-4x-DGX-Sparks-TensorFold/tree/8ffa67d53ef15bab997399135f85e8b0910f30be#prerequisites) with `NVFP4=1` and the `MODEL_ID`, `MODEL_REVISION` and `KIT_REF` from [`config/pins.env.example`](../config/pins.env.example). Use the pinned upstream layout during preparation, then mirror the resulting assets to the local mount path used by the measured launcher. Compare the served snapshot’s metadata with [`config/model-metadata.sha256`](../config/model-metadata.sha256). Obtain all checkpoint files and the kernel kit from their upstream repositories.

## Assemble the runtime

Build the comparator on a Linux ARM64 host from the pinned MiaAI recipe and its public patches.

```bash
./container/build-engine.sh miaai spark-bench:miaai-stock
```

The matched test used the same NVIDIA PyTorch 26.07 base, PyAV 18.1.0, and site-provided NCCL 2.30.7 compatibility library in both arms. Use `NCCL_LIBRARY` to give the local assembler the binary path. Its SHA-256 is pinned. A different library needs `ALLOW_DIFFERENT_NCCL=1` and constitutes a transport variation. Keep the chosen library identical on all four nodes and both arms. Four channels, Ring, and the NCCL transport and device ordering come from the launcher and site configuration. The site library was installed on the experiment cluster. Reproduction with that hash depends on access to the same library.

```bash
export NCCL_LIBRARY=/opt/site/lib/libnccl.so.2.30.7
./container/build-local-runtime.sh spark-bench:miaai-stock spark-bench:miaai-matched
export OPTIMIZED_APPLICATION_IMAGE=docker.io/xxx2c/dsv4.1-flash-on-spark@sha256:de9dfbe0bad68cd384d5020ac90c7c5bd9a6ba62e5862b762ef36926c0fb0589
./container/build-local-runtime.sh "$OPTIMIZED_APPLICATION_IMAGE" spark-bench:optimized-matched
```

Set `OPTIMIZED_APPLICATION_IMAGE` to the published Linux ARM64 application tag or digest from the image release. It provides the engine, the follower and rank-cache executables, the local grammar library, and upstream notices. The builder supplies the NVIDIA runtime and NCCL locally. Mount the model and kernel kit the same way as for the comparator. After local assembly, copy the two runtime images to all followers or build both everywhere. Check `tensorfold-native --help`, the four rank startup logs, and an OpenAI streaming completion with a short prompt. Confirm that the NCCL initialization logs show the intended RDMA links and no socket data fallback.

### Source and binary provenance

The measured MiaAI engine is built from recipe commit `8ffa67d53ef15bab997399135f85e8b0910f30be`. The local optimization started from the MiaAI `fcef6cf` series on TensorFold `5940208`. The recovered development source includes follow-on experiments. `tools/prepare-source.sh` verifies that all patches apply to the pinned commits. `container/build-engine.sh optimized spark-bench:optimized-source` builds that tree. The historical optimized engine is identified by its image config and binary hashes. Exact local runtime assembly requires the site NCCL overlay identified in the build receipt. The overlay source and build recipe were unavailable. The application package uses those binaries with ELF debug information stripped. We verified that their allocatable ELF sections kept the same contents and virtual addresses and ran the packaged server’s help command on the GB10 head. See [binary and base-image hashes](../container/application-provenance.json). The on-cluster benchmark command uses the original internal runtime.

## Run the one-hour replay

Use Linux with Python 3.11–3.13, `flock`, `timeout`, `curl` and `hf`. From the repository root, install the pinned harness and download the pinned data to a dedicated Hugging Face cache. Configure [`config/benchmark-site.sh.example`](../config/benchmark-site.sh.example) with the correct paths and SSH targets. Follow the launcher’s site example for mounts and RoCE. Check that it keeps `HOST`, `PORT`, `IMAGE`, `CONTAINER_NAME` and `STATE_DIR` overridable by the environment. The wrapper uses separate raw logs for each leg.

```bash
python3.12 -m venv /opt/spark-bench/.venv
source /opt/spark-bench/.venv/bin/activate
python -m pip install agentx-harness==1.0.14
./tools/pin-weka-256k.sh /opt/spark-bench/agentx-hf/hub
./bench/run-paired.sh /opt/spark-bench/benchmark-site.sh ./raw/pair-$(date -u +%Y%m%dT%H%M%SZ)
```

Each side uses the identical NVIDIA checkpoint revision, 1,048,576 server context, 16 decoder slots, 16,777,216 shared KV positions, DSpark, T=1, top-p=1, top-k=20, and the harness’s scenario defaults. Each leg creates fresh runtime KV, starts with the same startup smoke and AgentX warmup, and uses `first_turn_prefix` and seed 42. Persisted Mooncake KV and learned prefixes are disabled. The operating system manages file-page caches. We replayed in the order MiaAI C8, optimized C8, MiaAI C16, optimized C16. Each has a 3,600-second send window and a drain allowance up to 900 seconds. Output from AgentX stays in the local `raw` directory.

The optimized profile enables two prefill chunks per scheduling quantum and Engram read-ahead. It enables prepass with `TF_DS_PASS_MS=2.6,1.35` at C8 and leaves prepass disabled at C16. This compares complete configurations. The short-run single-variable evidence is in [`optimization-notes.csv`](../results/history/optimization-notes.csv).

## Read the results

```bash
python tools/agentx_metrics.py --suite ./raw/<run> --out ./results/matched-20261210.json
python -m pip install -r ./tools/report-requirements.txt
python tools/render_report.py --matched ./results/matched-20261210.json --html ./docs/report.html --site-date 2026-12-10
```

- X in the main plot is the AgentX slow-tail interactivity `1 / P90(request_latency_seconds / output_sequence_length)` over successful requests with output. Its Y value is cluster throughput divided by four accelerators. The alternate chart uses mean per-request `1 / ITL` and cluster throughput. The ratio of cluster throughput to mean `1 / ITL` has no direct interpretation as a user count.
- C counts configured agents. Read `effective_concurrency` for measured HTTP requests in flight and `effective_decode_concurrency` for client-estimated effective active decoding. Model-side gauges, where available, give an independent server measurement.
- TTFT and ITL come from AIPerf. ITL percentiles summarize the per-request inter-token metric. Queue values use actual instrumented server counters where supplied by the build. Reported P95/P99 queue bounds have histogram resolution.
- `output_tok_s` preserves AIPerf's `output_token_throughput`. Its effective denominator, `throughput_window_s`, is `total_osl / output_tok_s`. Compare it with `benchmark_duration_s`, the time from the first profiling request to the last response. `request_span_output_tok_s` uses the same `total_osl` over this second window. `profiling_completion` records the runner's counters, grace timeout and any future joins it reported at cleanup. These fields make the effect of a wait past the final response visible without modifying the harness export.
- The replay is closed-loop. The number of requests issued and the realized prompt mix can differ with speed and branch progress. The measured one-hour points are single runs per configuration. The HTML report also compares TTFT on Weka source turns that appeared exactly once in both arms with the same server prompt-token count. The matched subset reflects the cache residency and scheduling of its original run. Operating-system disk and memory figures include activity outside the engine, and host `MemAvailable` includes reclaimable memory.
- The matched Weka workload caps trace context at 256K. The 1M evidence includes historical Weka 1M replay, a local DAG and the server's admission boundary. Each run records its maximum observed input and protocol.

[AgentX harness and metric definitions](https://github.com/SemiAnalysisAI/agentx-harness/tree/agentx-v1.0.14) · [InferenceX methodology](https://inferencex.semianalysis.com/infx/agentx/methodology)
