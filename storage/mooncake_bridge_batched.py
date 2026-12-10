"""Stable, rank-local Mooncake bridge for TensorFold DSV41 snapshots."""
from __future__ import annotations

import argparse
import logging
import socketserver
import sqlite3
import struct
import time
from hashlib import blake2b
from pathlib import Path
from uuid import uuid4

from mooncake.store import MooncakeDistributedStore
from mooncake._store import ReplicaStatus

BLOCK = 4 << 20
MAX_UNCONFIRMED_BYTES = 32 << 20
DISK_CONFIRM_SECONDS = 8
HEADER = struct.Struct("<BQQQIIQ")
U64 = struct.Struct("<Q")
DIGEST = 16


def read_exact(stream, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise EOFError(f"incomplete frame: expected {size}, got {len(data)}")
    return data


def send_ack(stream, ok: bool) -> None:
    stream.write(b"\x01" if ok else b"\x00")
    stream.flush()


def checksum(data: bytes) -> bytes:
    return blake2b(data, digest_size=DIGEST).digest()


class Bridge(socketserver.TCPServer):
    allow_reuse_address = True

    def __init__(self, port: int, store: MooncakeDistributedStore, index_path: Path,
                 write_mib_s: float, read_mib_s: float = 0,
                 allow_fault_injection: bool = False):
        self.store = store
        self.allow_fault_injection = allow_fault_injection
        self.index = sqlite3.connect(index_path)
        self.index.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS extent_refs (
                logical_key TEXT PRIMARY KEY,
                content_key TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS extent_contents ON extent_refs(content_key);
            CREATE TABLE IF NOT EXISTS object_locations (
                object_key TEXT PRIMARY KEY,
                physical_key TEXT NOT NULL UNIQUE
            );
        """)
        self.bytes_per_second = write_mib_s * (1 << 20)
        self.write_available = time.monotonic()
        self.read_bytes_per_second = read_mib_s * (1 << 20)
        self.read_available = time.monotonic()
        self.new_bytes = 0
        self.reused_bytes = 0
        self.pending: dict[str, int] = {}
        super().__init__(("127.0.0.1", port), Handler)

    def server_close(self):
        super().server_close()
        self.index.close()

    def content_key(self, key: str) -> str | None:
        row = self.index.execute(
            "SELECT content_key FROM extent_refs WHERE logical_key = ?", (key,)
        ).fetchone()
        return row[0] if row else None

    def has_reference(self, key: str) -> bool:
        return self.index.execute(
            "SELECT 1 FROM extent_refs WHERE content_key = ? LIMIT 1", (key,)
        ).fetchone() is not None

    def physical_key(self, key: str) -> str:
        row = self.index.execute(
            "SELECT physical_key FROM object_locations WHERE object_key = ?", (key,)
        ).fetchone()
        return row[0] if row else key

    def discard_storage(self, keys: list[str]) -> None:
        for key in keys:
            self.pending.pop(key, None)
        with self.index:
            self.index.executemany(
                "DELETE FROM object_locations WHERE physical_key = ?", ((key,) for key in keys)
            )
        self.store.batch_remove(keys, True)

    def put_extent(self, namespace: int, rank: int, logical_key: str, payload: bytes) -> None:
        address = f"tf-dsv41:extent:{namespace:016x}:r{rank}:{checksum(payload).hex()}"
        old = self.content_key(logical_key)
        if self.has_reference(address) and self.store.is_exist(self.physical_key(address)) == 1:
            self.reused_bytes += len(payload)
        else:
            self.put(address, payload)
            self.new_bytes += len(payload)
        with self.index:
            self.index.execute(
                "INSERT OR REPLACE INTO extent_refs VALUES (?, ?)", (logical_key, address)
            )
        if old and old != address and not self.has_reference(old):
            self.discard_storage([self.physical_key(old)])

    def remove_objects(self, keys: list[str]) -> None:
        addresses = set()
        ordinary = []
        with self.index:
            for key in keys:
                address = self.content_key(key)
                if address is None:
                    ordinary.append(key)
                else:
                    addresses.add(address)
                    self.index.execute("DELETE FROM extent_refs WHERE logical_key = ?", (key,))
        ordinary.extend(address for address in addresses if not self.has_reference(address))
        if ordinary:
            self.discard_storage([self.physical_key(key) for key in ordinary])

    @staticmethod
    def object_key(namespace: int, key: int, rank: int, kind: int, offset: int) -> str:
        return f"tf-dsv41:v2:{namespace:016x}:{key:016x}:r{rank}:k{kind}:o{offset:016x}"

    @staticmethod
    def marker_key(namespace: int, key: int, rank: int, kind: int) -> str:
        return f"tf-dsv41:v2:{namespace:016x}:{key:016x}:r{rank}:k{kind}:commit"

    def descriptors(self, keys: list[str]) -> tuple[set[str], set[str]]:
        if not keys:
            return set(), set()
        descriptors = self.store.batch_get_replica_desc(keys)
        backed: set[str] = set()
        disk_only: set[str] = set()
        for key, replicas in descriptors.items():
            complete = [r for r in replicas if r.status == ReplicaStatus.COMPLETE]
            if any(r.is_local_disk_replica() for r in complete):
                backed.add(key)
                if all(r.is_local_disk_replica() for r in complete):
                    disk_only.add(key)
        return backed, disk_only

    def wait_complete(self, keys: list[str]) -> None:
        deadline = time.monotonic() + DISK_CONFIRM_SECONDS
        while True:
            backed, _ = self.descriptors(keys)
            if len(backed) == len(keys):
                return
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Mooncake disk replicas incomplete ({len(backed)}/{len(keys)})")
            time.sleep(0.1)

    def release_memory(self, keys: list[str]) -> None:
        if not keys:
            return
        pending = keys
        deadline = time.monotonic() + 8
        while pending:
            # Descriptor reads refresh the lease, so clear only after the 500 ms lease expires.
            time.sleep(0.6)
            self.store.batch_replica_clear(pending, self.store.get_hostname())
            backed, disk_only = self.descriptors(keys)
            if len(backed) != len(keys):
                raise RuntimeError("a disk replica was lost while committing the snapshot")
            pending = sorted(backed - disk_only)
            if pending and time.monotonic() >= deadline:
                raise TimeoutError(
                    f"could not release memory replicas: {len(disk_only)}/{len(keys)} are disk-only"
                )
        logging.info("disk_only objects=%d", len(keys))

    def put(self, key: str, payload: bytes) -> None:
        if sum(self.pending.values()) + len(payload) > MAX_UNCONFIRMED_BYTES:
            self.flush_writes()
        if self.bytes_per_second:
            wait = self.write_available - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.write_available = time.monotonic() + len(payload) / self.bytes_per_second
        previous = self.physical_key(key)
        # A new SDK key lets a logical object be written again after a disk bucket deletion.
        physical = f"tf-dsv41:object:{uuid4().hex}"
        if self.store.put(physical, checksum(payload) + payload) != 0:
            raise RuntimeError("Mooncake rejected snapshot object")
        try:
            with self.index:
                self.index.execute("INSERT OR REPLACE INTO object_locations VALUES (?, ?)", (key, physical))
        except sqlite3.Error:
            self.store.batch_remove([physical], True)
            raise
        self.pending[physical] = len(payload)
        if previous != key:
            self.discard_storage([previous])

    def flush_writes(self) -> None:
        if not self.pending:
            return
        keys = list(self.pending)
        try:
            self.wait_complete(keys)
            self.release_memory(keys)
        except Exception:
            self.discard_storage(keys)
            raise
        self.pending.clear()

    def pace_read(self, expected: int) -> None:
        if not self.read_bytes_per_second or expected <= 0:
            return
        wait = self.read_available - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.read_available = max(
            self.read_available, time.monotonic()
        ) + expected / self.read_bytes_per_second

    def get(self, key: str, expected: int) -> bytes:
        data = self.store.get(self.physical_key(key))
        if not data or len(data) != expected + DIGEST:
            raise LookupError(f"missing Mooncake object {key}")
        digest, payload = data[:DIGEST], data[DIGEST:]
        if checksum(payload) != digest:
            raise ValueError(f"checksum failed for {key}")
        return payload

    def objects(self, namespace: int, key: int, rank: int, kind: int, total: int) -> list[tuple[str, int]]:
        if total <= 0:
            raise ValueError("snapshot size must be positive")
        return [
            (
                self.object_key(namespace, key, rank, kind, offset),
                min(total - offset, BLOCK),
            )
            for offset in range(0, total, BLOCK)
        ]

    def commit(self, namespace: int, key: int, rank: int, kind: int, total: int) -> None:
        objects = self.objects(namespace, key, rank, kind, total)
        keys = list(dict.fromkeys(self.physical_key(self.content_key(key_) or key_) for key_, _ in objects))
        self.flush_writes()
        backed, disk_only = self.descriptors(keys)
        if len(backed) != len(keys) or len(disk_only) != len(keys):
            raise RuntimeError("snapshot commit requires all blocks on SSD")
        marker = self.marker_key(namespace, key, rank, kind)
        self.put(marker, U64.pack(total))
        self.flush_writes()
        logging.info(
            "commit namespace=%016x key=%016x rank=%d kind=%d bytes=%d blocks=%d",
            namespace,
            key,
            rank,
            kind,
            total,
            len(objects),
        )
        logging.info("extent_bytes_written_total=%d extent_bytes_reused_total=%d", self.new_bytes, self.reused_bytes)

    def load(self, namespace: int, key: int, rank: int, kind: int, offset: int, expected: int) -> bytes:
        marker = self.marker_key(namespace, key, rank, kind)
        committed = self.get(marker, 8)
        total = U64.unpack(committed)[0]
        if offset < 0 or offset + expected > total:
            raise ValueError("read exceeds committed snapshot")
        self.pace_read(expected)
        object_key = self.object_key(namespace, key, rank, kind, offset)
        reads_before = self.store.get_offload_rpc_read_count()
        payload = self.get(self.content_key(object_key) or object_key, expected)
        disk_reads = self.store.get_offload_rpc_read_count() - reads_before
        logging.info(
            "load namespace=%016x key=%016x rank=%d kind=%d offset=%d bytes=%d offload_rpc_reads=%d",
            namespace,
            key,
            rank,
            kind,
            offset,
            expected,
            disk_reads,
        )
        return payload

    def remove(self, namespace: int, key: int, rank: int, kind: int, total: int) -> None:
        objects = self.objects(namespace, key, rank, kind, total)
        keys = [key_ for key_, _ in objects]
        keys.append(self.marker_key(namespace, key, rank, kind))
        self.remove_objects(keys)
        logging.info(
            "remove namespace=%016x key=%016x rank=%d kind=%d bytes=%d blocks=%d",
            namespace,
            key,
            rank,
            kind,
            total,
            len(objects),
        )


class Handler(socketserver.StreamRequestHandler):
    timeout = 90

    def handle(self) -> None:
        try:
            header = read_exact(self.rfile, HEADER.size)
            op, namespace, key, offset, rank, kind, length = HEADER.unpack(header)
            bridge: Bridge = self.server  # type: ignore[assignment]
            if op == 4:
                if length == 0 or length > BLOCK or offset % BLOCK:
                    raise ValueError("invalid block geometry")
                payload = read_exact(self.rfile, length)
                logical = bridge.object_key(namespace, key, rank, kind, offset)
                if kind == 2:
                    bridge.put_extent(namespace, rank, logical, payload)
                else:
                    bridge.put(logical, payload)
                send_ack(self.wfile, True)
            elif op == 5:
                payload = bridge.load(namespace, key, rank, kind, offset, length)
                send_ack(self.wfile, True)
                self.wfile.write(U64.pack(len(payload)))
                self.wfile.write(payload)
                self.wfile.flush()
            elif op == 6:
                bridge.remove(namespace, key, rank, kind, length)
                send_ack(self.wfile, True)
            elif op == 7:
                bridge.commit(namespace, key, rank, kind, length)
                send_ack(self.wfile, True)
            elif op == 8 and bridge.allow_fault_injection:
                if offset % BLOCK:
                    raise ValueError("unaligned block offset")
                object_key = bridge.object_key(namespace, key, rank, kind, offset)
                bridge.remove_objects([object_key])
                logging.info("injected_missing_block %s", object_key)
                send_ack(self.wfile, True)
            else:
                raise ValueError(f"unknown operation {op}")
        except Exception as exc:
            logging.warning("snapshot bridge request failed: %s", exc)
            try:
                send_ack(self.wfile, False)
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=50187)
    parser.add_argument("--master-port", type=int, default=50185)
    parser.add_argument("--hostname-port", type=int, default=50188)
    parser.add_argument("--disk-path", type=Path, required=True)
    parser.add_argument("--memory-mib", type=int, default=640)
    parser.add_argument("--write-mib-s", type=float, default=64, help="Per-rank ingress rate for new snapshot objects")
    parser.add_argument("--read-mib-s", type=float, default=0, help="Per-rank restore/read rate limit; 0 disables pacing")
    parser.add_argument("--allow-fault-injection", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.write_mib_s <= 1024:
        parser.error("--write-mib-s must be between 0 and 1024")
    if not 0 <= args.read_mib_s <= 1024:
        parser.error("--read-mib-s must be between 0 and 1024")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    store = MooncakeDistributedStore()
    result = store.setup(
        local_hostname=f"127.0.0.1:{args.hostname_port}",
        metadata_server="P2PHANDSHAKE",
        global_segment_size=args.memory_mib << 20,
        local_buffer_size=32 << 20,
        protocol="tcp",
        rdma_devices="",
        master_server_addr=f"127.0.0.1:{args.master_port}",
        enable_ssd_offload=True,
        ssd_offload_path=str(args.disk_path),
    )
    if result != 0:
        raise RuntimeError(f"Mooncake Store setup failed ({result})")
    try:
        with Bridge(args.port, store, args.disk_path.with_suffix(".refs.sqlite3"), args.write_mib_s,
                    args.read_mib_s, args.allow_fault_injection) as server:
            logging.info("bridge_ready_v2 port=%d disk=%s", args.port, args.disk_path)
            server.serve_forever()
    finally:
        store.close()


if __name__ == "__main__":
    main()
