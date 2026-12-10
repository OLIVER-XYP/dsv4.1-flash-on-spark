# Reproduce the Mooncake SSD KV path

The historical TensorFold storage tests used a local Mooncake master and a local bridge on every Spark. The engine splits each rank's snapshot into 4 MiB objects, and the [`storage/mooncake_bridge_batched.py`](../storage/mooncake_bridge_batched.py) bridge batches disk confirmations, records a per-rank commit marker and deduplicates extents by content. The engine checks the four-rank snapshot before reuse. Separate read and write limits pace Mooncake traffic on the same SSD as Engram.

Use a dedicated local NVMe directory and the Linux ARM64 `mooncake-transfer-engine-non-cuda==0.3.14` SDK used in the storage runs. Expose that SDK to Python and the master through your installation's `PYTHONPATH` and `LD_LIBRARY_PATH`. Use trusted, dedicated nodes, and bind the master and bridge to loopback. With the master binary on `PATH`, run on each rank:

```bash
export MOONCAKE_OFFLOAD_LOCAL_BUFFER_SIZE_BYTES=67108864
export MOONCAKE_OFFLOAD_STORAGE_BACKEND_DESCRIPTOR=bucket_storage_backend
export MOONCAKE_OFFLOAD_FLUSH_PARTIAL_BUCKETS=true
export MOONCAKE_OFFLOAD_ENABLE_DISK_WATERMARK_EVICTION=true
export MOONCAKE_OFFLOAD_HEARTBEAT_INTERVAL_SECONDS=1
export MOONCAKE_OFFLOAD_BUCKET_EVICTION_POLICY=lru
MOONCAKE_OFFLOAD_BUCKET_MAX_PHYSICAL_BYTES=34359738368 \
MOONCAKE_OFFLOAD_TOTAL_SIZE_LIMIT_BYTES=34359738368 \
MOONCAKE_OFFLOAD_BUCKET_MAX_TOTAL_SIZE=34359738368 \
mooncake_master --rpc_address=127.0.0.1 --rpc_port=50595 \
  --metrics_host=127.0.0.1 --metrics_port=50596 \
  --enable_offload=true --offload_on_evict=false --promotion_on_hit=false \
  --eviction_high_watermark_ratio=0.55 --eviction_ratio=0.40 \
  --client_active_ttl_sec=5 --client_suspicion_ttl_sec=10 --default_kv_lease_ttl=500
```

In a second process with the same common Mooncake environment, run the bridge for that rank. Choose a directory beside its other NVMe data and a free hostname port. The supervised configuration used a new hostname port after a restart.

```bash
install -d -m 0700 /mnt/nvme/tensorfold-kv
MOONCAKE_OFFLOAD_BUCKET_MAX_PHYSICAL_BYTES=137438953472 \
MOONCAKE_OFFLOAD_TOTAL_SIZE_LIMIT_BYTES=137438953472 \
MOONCAKE_OFFLOAD_BUCKET_MAX_TOTAL_SIZE=137438953472 \
python -u storage/mooncake_bridge_batched.py \
  --port 50589 --master-port 50595 --hostname-port 50601 \
  --disk-path /mnt/nvme/tensorfold-kv --memory-mib 128 \
  --write-mib-s 128 --read-mib-s 128
```

Use a matching TensorFold engine with the snapshot patch. Pass `TF_DS_MOONCAKE_PORT=50589` to all four rank containers with host networking and set rank 0's `--learn --learn-dir /learn --learn-gib 64 --prompt-cache-gib 12` arguments against a private `/learn` mount. To test idle-session offload, use `TF_DS_MOONCAKE_IDLE_SECONDS=20` and `TF_DS_MOONCAKE_MIN_TOKENS=32768`. Confirm a disk commit on each rank and compare the same continuation before and after GPU prefix eviction. Time restores both with an idle SSD and under Engram reads. The [storage results](../results/history/storage-and-context.csv) describe the historical tests. The one-hour 256K matched runner uses fresh runtime KV with the persistence path disabled.

[Upstream Mooncake SSD offload guide](https://github.com/kvcache-ai/Mooncake/blob/main/docs/source/deployment/ssd/ssd-offload.md)
