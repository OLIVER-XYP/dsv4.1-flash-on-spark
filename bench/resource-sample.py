#!/usr/bin/env python3
"""Read low-overhead counters from one GB10 host. All timestamps are Unix UTC."""
import json
import signal
import time
from pathlib import Path


def contents(path):
    try:
        return path.read_text().strip()
    except (OSError, ValueError):
        return None


def disk_stats():
    rows = (contents(Path('/proc/diskstats')) or '').splitlines()
    return {fields[2]: [int(value) for value in fields[3:]] for row in rows
            if (fields := row.split())[2].startswith('nvme') and 'p' not in fields[2]}


def rdma_data():
    result = {}
    for port in Path('/sys/class/infiniband').glob('*/ports/*'):
        counters = port / 'counters'
        result[f'{port.parent.parent.name}/{port.name}'] = {
            counter: contents(counters / counter) for counter in (
                'port_xmit_data', 'port_rcv_data', 'port_xmit_wait', 'port_rcv_errors', 'link_downed')}
    return result


def memory_info():
    fields = {'MemTotal', 'MemAvailable', 'Cached', 'Shmem', 'Mlocked', 'Unevictable', 'SwapFree'}
    return {key: int(value.split()[0]) * 1024 for row in (contents(Path('/proc/meminfo')) or '').splitlines()
            if (entry := row.split(':', 1)) and (key := entry[0]) in fields and (value := entry[1])}


if __name__ == '__main__':
    # A closed SSH stream terminates the sampler rather than leaving it running on a worker.
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    while True:
        print(json.dumps({'unix_ns': time.time_ns(), 'diskstats': disk_stats(), 'memory_bytes': memory_info(),
                          'memory_pressure': contents(Path('/proc/pressure/memory')), 'rdma': rdma_data()}), flush=True)
        time.sleep(5)
