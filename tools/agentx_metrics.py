#!/usr/bin/env python3
"""Export public-safe numerical measurements from the private AgentX receipts."""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from statistics import fmean

METRICS = {
    'benchmark_duration_s': ('benchmark_duration', 'avg', 1),
    'request_count': ('request_count', 'avg', 1),
    'error_pct': ('request_error_rate', 'avg', 1),
    'output_tok_s': ('output_token_throughput', 'avg', 1),
    'input_tok_s': ('input_token_throughput', 'avg', 1),
    'usage_output_tokens': ('total_usage_completion_tokens', 'avg', 1),
    'client_counted_output_tokens': ('total_osl', 'avg', 1),
    'input_tokens_p50': ('input_sequence_length', 'p50', 1),
    'output_tokens_p50': ('output_sequence_length', 'p50', 1),
    'request_latency_p99_s': ('request_latency', 'p99', .001),
    'ttft_sample_count': ('time_to_first_token', 'count', 1),
    'itl_sample_count': ('inter_token_latency', 'count', 1),
    'decode_tok_s_user_mean': ('output_token_throughput_per_user', 'avg', 1),
    'decode_tok_s_user_p50': ('output_token_throughput_per_user', 'p50', 1),
    'e2e_interactivity_p90': ('e2e_normalized_interactivity_p90', 'avg', 1),
    'e2e_interactivity_p75': ('e2e_normalized_interactivity_p75', 'avg', 1),
    'cache_read_pct': ('overall_usage_prompt_cache_read_pct', 'avg', 1),
    'input_tokens_max': ('usage_prompt_tokens', 'max', 1),
    'output_tokens_max': ('usage_completion_tokens', 'max', 1),
}
for field, metric, multiplier in (
    ('ttft_s', 'time_to_first_token', .001),
    ('itl_ms', 'inter_token_latency', 1),
    ('http_inflight', 'effective_concurrency', 1),
    ('client_decoding', 'effective_decode_concurrency', 1),
):
    for stat in ('avg', 'p50', 'p95', 'p99', 'max'):
        METRICS[f'{field}_{stat}'] = (metric, stat, multiplier)

LOG_PREFIX = r'^\d{2}:\d{2}:\d{2}\.\d+\s+\w+\s+'
PROFILE_PHASE = LOG_PREFIX + r'Phase profiling \(profiling\) '
SENDING_COMPLETE = re.compile(PROFILE_PHASE + r'sending complete \| sent=([\d,]+),')
PHASE_COMPLETE = re.compile(
    PROFILE_PHASE + r'complete \| completed=([\d,]+), cancelled=([\d,]+), errors=([\d,]+) '
    r'\| (?:sessions: [^|]* \| )?elapsed=(\d+\.\d+)s( \| grace_period_timeout=True)?'
)
PENDING_JOINS = re.compile(
    LOG_PREFIX + r'BranchOrchestrator leaked state at cleanup: (\d+) active_joins, (\d+) future_joins,'
)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def percentile(values, p):
    if not values:
        return None
    values = sorted(values)
    index = (len(values) - 1) * p
    left, right = math.floor(index), math.ceil(index)
    return values[left] + (index - left) * (values[right] - values[left])


def stats(name, values):
    if not values:
        return {}
    return {f'{name}_avg': fmean(values), f'{name}_p50': percentile(values, .50),
            f'{name}_p95': percentile(values, .95), f'{name}_p99': percentile(values, .99),
            f'{name}_max': max(values), f'{name}_sample_count': len(values)}


def json_lines(path, allow_partial=False):
    if path.exists():
        with path.open() as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    if not allow_partial:
                        raise


def receipt(path):
    raw = json.loads(path.read_text())
    result = {}
    for label, (metric, stat, multiplier) in METRICS.items():
        value = raw.get(metric, {}).get(stat)
        result[label] = value * multiplier if number(value) else None
    value = result['output_tok_s']
    result['output_tok_s_chip'] = value / 4 if value is not None else None
    tokens = result['client_counted_output_tokens']
    span = result['benchmark_duration_s']
    # AIPerf uses total_osl / observation_duration for the exported throughput.
    # benchmark_duration can be shorter when the runner waits after the last response.
    result['throughput_window_s'] = tokens / value if tokens is not None and value else None
    result['request_span_output_tok_s'] = tokens / span if tokens is not None and span else None
    errors = raw.get('error_summary')
    result['errors'] = (sum(entry['count'] for entry in errors)
                        if isinstance(errors, list) and all(number(entry.get('count')) for entry in errors)
                        else None)
    result['cancelled'] = raw.get('was_cancelled')
    validity = raw.get('submission_valid', raw.get('metadata', {}).get('submission_valid'))
    result['submission_valid'] = validity if type(validity) is bool else None
    result['benchmark_id'] = raw.get('benchmark_id')
    result['scenario'] = raw.get('metadata', {}).get('scenario')
    result['dataset'] = raw.get('metadata', {}).get('dataset', {}).get('hf_dataset_name')
    result['duration_coverage'] = raw.get('metadata', {}).get('metric_duration_coverage')
    result['branch_stats'] = raw.get('branch_stats')
    return result


def profiling_completion(path):
    """Extract counters from the profiling lifecycle notices, never log content."""
    if not path.exists():
        return {}
    result = {}
    with path.open(errors='replace') as stream:
        for line in stream:
            if match := SENDING_COMPLETE.match(line):
                result['sent_http'] = int(match[1].replace(',', ''))
            elif match := PHASE_COMPLETE.match(line):
                for key, value in zip(('completed_http', 'cancelled_http', 'http_errors'), match.groups()[:3]):
                    result[key] = int(value.replace(',', ''))
                result['elapsed_s'] = float(match[4])
                result['grace_period_timed_out'] = match[5] is not None
            elif 'elapsed_s' in result and (match := PENDING_JOINS.match(line)):
                result['cleanup_active_joins'] = int(match[1])
                result['cleanup_future_joins'] = int(match[2])
    return result


def profiling_window(records):
    starts, ends = [], []
    for row in records:
        meta = row.get('metadata', {})
        if meta.get('benchmark_phase') != 'profiling':
            continue
        start, end = meta.get('request_start_ns'), meta.get('request_end_ns')
        if number(start) and number(end) and end >= start > 0:
            starts.append(start)
            ends.append(end)
    return (min(starts), max(ends)) if starts else (None, None)


def prom_values(lines):
    values = {}
    for line in lines:
        key, _, value = line.rpartition(' ')
        try:
            values[key] = float(value)
        except ValueError:
            continue
    return values


def series_delta(series, key):
    samples = [sample[key] for sample in series if number(sample.get(key))]
    if len(samples) < 2 or any(b < a for a, b in zip(samples, samples[1:])):
        return None
    return samples[-1] - samples[0]


def server_telemetry(phase, start_ns, end_ns):
    if start_ns is None:
        return {}
    measured = [sample for sample in json_lines(phase / 'server-gauges.jsonl', allow_partial=True)
                if start_ns <= sample['unix_ns'] <= end_ns and 'metrics' in sample]
    if not measured:
        return {}
    series = [prom_values(sample['metrics']) for sample in measured]
    result = {'server_samples': len(measured)}
    for field, keys in (
        ('server_decoding', ('tensorfold:requests_decoding', 'tensorfold:num_requests_decoding')),
        ('server_waiting', ('tensorfold:requests_waiting', 'tensorfold:num_requests_waiting')),
        ('server_running', ('tensorfold:requests_running', 'tensorfold:num_requests_running')),
        ('server_peak_active_gib', ('tensorfold:device_memory_peak_bytes',)),
    ):
        values = [value for sample in series for value in [next((sample[key] for key in keys if key in sample), None)]
                  if number(value)]
        scale = 2**30 if field.endswith('_gib') else 1
        result.update(stats(field, [value / scale for value in values]))
    connections = [sample.get('health', {}).get('live', {}).get('connections') for sample in measured]
    result.update(stats('server_http_connections', [value for value in connections if number(value)]))
    rounds = series_delta(series, 'tensorfold:model_draft_rounds_total')
    accepted = series_delta(series, 'tensorfold:model_draft_accepted_total')
    if accepted is not None and rounds:
        result['dspark_accepted_per_round'] = accepted / rounds
    drafted = series_delta(series, 'tensorfold:spec_decode_num_draft_tokens_total')
    spec_accepted = series_delta(series, 'tensorfold:spec_decode_num_accepted_tokens_total')
    if spec_accepted is not None and drafted:
        result['dspark_draft_token_accept_pct'] = 100 * spec_accepted / drafted
    queue_sum = series_delta(series, 'tensorfold:lane_queue_seconds_sum')
    queue_count = series_delta(series, 'tensorfold:lane_queue_seconds_count')
    if queue_count and queue_sum is not None:
        result['lane_queue_mean_s'] = queue_sum / queue_count
        buckets = []
        for key in series[-1]:
            label = re.fullmatch(r'tensorfold:lane_queue_seconds_bucket\{le="([^"]+)"\}', key)
            if label and (count := series_delta(series, key)) is not None:
                buckets.append((float(label[1]), count))
        for p in (95, 99):
            bound = next((limit for limit, count in sorted(buckets) if count >= p / 100 * queue_count), None)
            result[f'lane_queue_p{p}_bucket_upper_s'] = bound if number(bound) else None
    return result


def rank_resources(phase, start_ns, end_ns):
    if start_ns is None:
        return []
    output = []
    for rank in range(4):
        samples = [row for row in json_lines(phase / f'rank{rank}-resources.jsonl', allow_partial=True)
                   if start_ns <= row['unix_ns'] <= end_ns]
        if len(samples) < 2:
            continue
        memory = [row.get('memory_bytes', {}) for row in samples]
        available = [row['MemAvailable'] / 2**30 for row in memory if 'MemAvailable' in row]
        locked = [row['Mlocked'] / 2**30 for row in memory if 'Mlocked' in row]
        devices = defaultdict(list)
        for row in samples:
            for device, data in row.get('diskstats', {}).items():
                devices[device].append((row['unix_ns'], data))
        disks = []
        for device, data in sorted(devices.items()):
            first_ns, first = data[0]
            last_ns, last = data[-1]
            seconds = (last_ns - first_ns) / 1e9
            if seconds <= 0 or len(last) < 11:
                continue
            delta = [b - a for a, b in zip(first, last)]
            if any(delta[index] < 0 for index in (0, 2, 3, 4, 6, 7, 10)):
                continue
            # Linux diskstats sectors are 512 bytes. Weighted I/O ms / wall ms is average queue depth.
            disks.append({'device': device, 'read_mib_s': delta[2] / 2048 / seconds,
                          'write_mib_s': delta[6] / 2048 / seconds,
                          'read_await_ms': delta[3] / delta[0] if delta[0] else None,
                          'write_await_ms': delta[7] / delta[4] if delta[4] else None,
                          'avg_queue_depth': delta[10] / (seconds * 1000)})
        output.append({'rank': rank, 'samples': len(samples), 'min_mem_available_gib': min(available, default=None),
                       'max_locked_gib': max(locked, default=None), 'nvme': disks})
    return output


def paired_phase(directory, variant, clients):
    phase = directory / f'{variant}-c{clients}'
    artifact = phase / 'agentx/artifacts/profile_export_aiperf.json'
    status_path = phase / 'agentx.status'
    result = {'series': variant, 'clients': clients, 'evidence': 'matched', 'send_window_s': 3600,
              'status': 'pending', 'errors': None}
    if not status_path.exists():
        return result
    status = int(status_path.read_text().strip())
    result['harness_exit'] = status
    for field in ('start-utc', 'end-utc'):
        path = phase / 'agentx' / f'{field}.txt'
        if path.exists():
            result[field] = path.read_text().strip()
    if not artifact.exists():
        result['status'] = 'no-profiling-export'
        return result
    result.update(receipt(artifact))
    result['profiling_completion'] = profiling_completion(phase / 'agentx/agentx.log')
    coverage = next((row for row in result.get('duration_coverage') or [] if row.get('phase_name') == 'profiling'), {})
    coverage_pass = (coverage.get('expected_duration_seconds') == 3600 and
                     all(number(coverage.get(key)) and coverage[key] >= .95
                         for key in ('ttft_ratio', 'inter_token_latency_ratio')))
    counts_pass = (number(result['request_count']) and result['request_count'] > 0 and
                   number(result['output_tok_s']) and number(result['e2e_interactivity_p90']))
    result['status'] = ('complete' if status == 0 and coverage_pass and counts_pass and not result['cancelled']
                        else 'partial-or-failed')
    result['formal_coverage_passed'] = coverage_pass
    records = json_lines(phase / 'agentx/artifacts/profile_export.jsonl')
    start_ns, end_ns = profiling_window(records)
    result.update(server_telemetry(phase, start_ns, end_ns))
    result['rank_resources'] = rank_resources(phase, start_ns, end_ns)
    return result



def source_turn_ttft(phase):
    """Keep TTFT and server input length for each completed Weka source turn."""
    groups = defaultdict(list)
    for row in json_lines(phase / 'agentx/artifacts/profile_export.jsonl'):
        meta = row['metadata']
        if (meta.get('benchmark_phase') != 'profiling' or meta.get('was_cancelled')
                or meta.get('context_overflow_skip') or row.get('error')):
            continue
        if not meta.get('source_trace_id') or type(meta.get('source_outer_idx')) is not int:
            continue
        identity = tuple(meta.get(key) for key in (
            'source_trace_id', 'source_outer_idx', 'source_inner_idx', 'source_kind', 'turn_index'))
        metrics = row.get('metrics', {})
        ttft = metrics.get('time_to_first_token', {})
        tokens = metrics.get('usage_prompt_tokens', {}).get('value')
        value = ttft.get('value')
        if ttft.get('unit') == 'ms' and number(value) and number(tokens) and tokens > 0:
            groups[identity].append((tokens, value / 1000))
    return groups


def same_turn_ttft(directory, clients):
    """Compare the shared trace subset without exporting identities or payloads."""
    reference = source_turn_ttft(directory / f'miaai-c{clients}')
    optimized = source_turn_ttft(directory / f'optimized-c{clients}')
    pairs = []
    common = reference.keys() & optimized.keys()
    for key in common:
        if len(reference[key]) == len(optimized[key]) == 1:
            (base_tokens, base_ttft), = reference[key]
            (lab_tokens, lab_ttft), = optimized[key]
            if base_tokens == lab_tokens:
                pairs.append((base_ttft, lab_ttft))
    result = {'shared_source_turns': len(common), 'equal_input_unique_pairs': len(pairs)}
    result.update(stats('miaai_ttft_s', [base for base, _ in pairs]))
    result.update(stats('optimized_ttft_s', [lab for _, lab in pairs]))
    result.update(stats('paired_ttft_change_s', [lab - base for base, lab in pairs]))
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', type=Path, help='Directory holding the four raw matched-run subdirectories')
    parser.add_argument('--receipt', type=Path, help='Export a single AIPerf JSON as a public-safe receipt')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if args.receipt:
        data = receipt(args.receipt)
    elif args.suite:
        data = []
        for clients in (8, 16):
            base = paired_phase(args.suite, 'miaai', clients)
            lab = paired_phase(args.suite, 'optimized', clients)
            if base['status'] == lab['status'] == 'complete':
                lab['same_turn_ttft'] = same_turn_ttft(args.suite, clients)
            data.extend((base, lab))
    else:
        parser.error('one of --suite and --receipt is required')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    main()
