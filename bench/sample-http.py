#!/usr/bin/env python3
"""Sample server gauges independently of the AgentX request recorder."""
import json
import sys
import time
from urllib.request import urlopen

api = sys.argv[1]
metric_prefixes = (
    'tensorfold:requests_', 'tensorfold:num_requests_', 'tensorfold:spec_decode_',
    'tensorfold:model_draft_', 'tensorfold:device_memory_', 'tensorfold:lane_queue_',
    'tensorfold:prefix_cache_', 'tensorfold:mooncake_', 'tensorfold:kv_cache_',
)

while True:
    sample = {'unix_ns': time.time_ns()}
    try:
        with urlopen(f'{api}/health', timeout=2) as response:
            sample['health'] = json.load(response)
        with urlopen(f'{api}/metrics', timeout=2) as response:
            sample['metrics'] = [line for line in response.read().decode().splitlines()
                                 if line.startswith(metric_prefixes)]
    except (OSError, ValueError) as error:
        sample['error'] = str(error)
    print(json.dumps(sample), flush=True)
    time.sleep(max(0.1, 2 - (time.time_ns() - sample['unix_ns']) / 1e9))
