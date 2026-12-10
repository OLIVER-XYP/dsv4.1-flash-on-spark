#!/usr/bin/env python3
"""Build the standalone Chinese HTML report and its two publication figures."""
from __future__ import annotations

import argparse
import base64
import csv
import json
from datetime import date
from html import escape
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
from matplotlib.transforms import Bbox

ROOT = Path(__file__).resolve().parents[1]
SERIES = {
    'miaai': ('MiaAI upstream', 'MiaAI 上游', '#7450aa', 'o', '-'),
    'optimized': ('Optimized build', '优化版', '#067a63', 'D', '-'),
    'historical': ('Archived Dec 7 optimized', '12 月 7 日归档优化版', '#637687', 's', '--'),
    'dec03': ('Archived Dec 3 local baseline', '12 月 3 日本地派生基线', '#a45919', '^', ':'),
}
PRETTY = {'pending': '待归档', 'no-profiling-export': '无正式采样导出',
          'partial-or-failed': '部分完成或失败', 'complete': '完成'}


def num(row, key, digits=2):
    value = row.get(key)
    return f'{value:,.{digits}f}' if isinstance(value, (int, float)) else '—'


def make_plot(rows, x_key, y_key, xlabel, ylabel, output):
    complete = [row for row in rows if row['status'] == 'complete'
                and isinstance(row.get(x_key), (int, float)) and isinstance(row.get(y_key), (int, float))]
    if not complete:
        return None
    fig, ax = plt.subplots(figsize=(8.0, 5.45), layout='constrained')
    fig.patch.set_facecolor('white')
    ax.set_facecolor('#f9fbfc')
    ax.grid(color='#e1e9ed', linewidth=.8)
    ax.set_axisbelow(True)
    ax.spines[['right', 'top']].set_visible(False)
    for key in ('bottom', 'left'):
        ax.spines[key].set_color('#688393')
    ax.tick_params(color='#718b97', labelcolor='#252e36', length=4)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=7, min_n_ticks=5))
    ax.xaxis.set_major_locator(MaxNLocator(nbins=7, min_n_ticks=5))
    ax.set(xlim=(0, 1.20 * max(row[x_key] for row in complete)),
           ylim=(0, 1.24 * max(row[y_key] for row in complete)), xlabel=xlabel, ylabel=ylabel)
    labels = []
    for name, (legend, _, color, marker, line) in SERIES.items():
        points = sorted((row for row in complete if row['series'] == name), key=lambda row: row['clients'])
        if not points:
            continue
        ax.plot([point[x_key] for point in points], [point[y_key] for point in points],
                color=color, marker=marker, linestyle=line, linewidth=2 if name in ('miaai', 'optimized') else 1.3,
                markersize=7, markeredgecolor='white', markeredgewidth=.9, label=legend)
        labels.extend((point, name, color) for point in points)
    legend = ax.legend(loc='lower right', frameon=True, facecolor='white', edgecolor='#dce6eb', framealpha=.96)
    fig.canvas.draw()
    render = fig.canvas.get_renderer()
    occupied = [legend.get_window_extent(render)]
    for point, _, _ in labels:
        px, py = ax.transData.transform((point[x_key], point[y_key]))
        occupied.append(Bbox.from_extents(px - 8, py - 8, px + 8, py + 8))
    for point, name, color in labels:
        timeout = point.get('profiling_completion', {}).get('grace_period_timed_out')
        text = f'C{point["clients"]}' + ('*' if timeout else '')
        annotation = ax.annotate(text, (point[x_key], point[y_key]), xytext=(0, 0), textcoords='offset points',
                                 fontsize=9, color=color, clip_on=True, annotation_clip=False,
                                 weight='bold' if name in ('miaai', 'optimized') else 'normal')
        annotation.set_in_layout(False)
        for offset in ((8, 6), (8, -14), (-24, 8), (-26, -16), (8, 16), (8, -24), (-34, 2), (18, 4)):
            annotation.set_position(offset)
            box = annotation.get_window_extent(render).expanded(1.12, 1.22)
            if ax.bbox.contains(*box.min) and ax.bbox.contains(*box.max) and not any(box.overlaps(item) for item in occupied):
                break
        occupied.append(box)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=175)
    plt.close(fig)
    return output


def embed_image(path, alt):
    if not path:
        return '<p>等正式运行导出后生成对照曲线。</p>'
    encoded = base64.b64encode(path.read_bytes()).decode('ascii')
    return f'<img alt="{escape(alt)}" loading="lazy" src="data:image/png;base64,{encoded}">'


def table(head, rows):
    headers = ''.join(f'<th scope="col">{escape(str(item))}</th>' for item in head)
    x = []
    for row in rows:
        heading, *data = row
        cells = ''.join(f'<td>{escape(str(item))}</td>' for item in data)
        x.append(f'<tr><th scope="row">{escape(str(heading))}</th>{cells}</tr>')
    body = ''.join(x)
    return f'<div class="scroll" tabindex="0" aria-label="可水平滚动的数据表"><table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div>'


def format_range(row, metric, labels):
    return ' / '.join(num(row, f'{metric}_{label}') for label in labels)


def comparison_rows(current):
    i = {(row['series'], row['clients']):row for row in current if row['status'] == 'complete'}
    fields = [('AIPerf 集群输出 tok/s','output_tok_s'),
              ('按请求跨度集群输出 tok/s','request_span_output_tok_s'),
              ('端到端 P90 tok/s/user','e2e_interactivity_p90'),
              ('纯解码均值 tok/s/user','decode_tok_s_user_mean'),('TTFT P95 s','ttft_s_p95'),
              ('TTFT P99 s','ttft_s_p99'),('ITL P99 ms','itl_ms_p99')]
    result = []
    for clients in (8, 16):
        if ('miaai', clients) not in i or ('optimized', clients) not in i:
            continue
        base, opt = i['miaai', clients], i['optimized', clients]
        for name, metric in fields:
            a, b = base.get(metric), opt.get(metric)
            if isinstance(a,(float,int)) and isinstance(b,(float,int)) and a != 0:
                delta = (b / a - 1) * 100
                result.append((f'C{clients} {name}',f'{a:.2f}',f'{b:.2f}',f'{delta:+.1f}%'))
    return result


def main_result(rows):
    chunks = []
    for clients in (8, 16):
        data = {row['series']: row for row in rows if row['clients'] == clients and row['status'] == 'complete'}
        if len(data) != 2:
            continue
        a, b = data['miaai'], data['optimized']
        change = 100 * (b['output_tok_s'] / a['output_tok_s'] - 1)
        chunks.append(f'C{clients} 的 AIPerf 输出吞吐为 {a["output_tok_s"]:.2f} → '
                      f'{b["output_tok_s"]:.2f} tok/s（{change:+.1f}%），TTFT P99 为 '
                      f'{num(a,"ttft_s_p99")} → {num(b,"ttft_s_p99")} 秒。')
        if any(row.get('profiling_completion', {}).get('grace_period_timed_out') for row in (a, b)):
            chunks.append(f'本档出现排空超时，按请求跨度重算为 '
                          f'{num(a,"request_span_output_tok_s")} → {num(b,"request_span_output_tok_s")} tok/s。')
    return ' '.join(chunks) if chunks else '同口径配对结果尚未齐全，图中的历史点来自已归档的一小时采样。'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--matched', type=Path, required=True, help='Sanitized output of agentx_metrics.py')
    parser.add_argument('--html', type=Path, required=True)
    parser.add_argument('--site-date', type=date.fromisoformat, required=True,
                        help='Date as observed in Asia/Shanghai (YYYY-MM-DD)')
    args = parser.parse_args()
    current = json.loads(args.matched.read_text())
    history_dir = ROOT / 'results/history'
    past = json.loads((history_dir / 'agentx-256k-1h.json').read_text())
    weka_1m = json.loads((history_dir / 'weka-1m.json').read_text())
    comparison = comparison_rows(current)
    figures = args.html.parent / 'figures'
    x = make_plot(current + past, 'e2e_interactivity_p90', 'output_tok_s_chip',
                  'E2E normalized interactivity P90 (tok/s/user)', 'Output throughput per GB10 (tok/s)', figures / 'agentx-interactivity.png')
    y = make_plot(current + past, 'decode_tok_s_user_mean', 'output_tok_s',
                  'Mean decode rate per user (tok/s/user)', 'Aggregate output throughput (tok/s)', figures / 'decode-user-rate.png')
    measures = []
    telemetry = []
    resources = []
    validity_rows = []
    timing_rows = []
    drain_notes = []
    for row in current + past:
        label = f'{SERIES[row["series"]][1]} C{row["clients"]}'
        status = PRETTY.get(row['status'], row['status'])
        data = row if row['status'] == 'complete' else {}
        counts = ' / '.join(num(data, k, 0) for k in ('request_count','errors'))
        measures.append((label,status,counts,num(data,'error_pct',3), num(data,'benchmark_duration_s'), num(data,'output_tok_s'),
                         num(data,'output_tok_s_chip'),num(data,'e2e_interactivity_p90'),
                         num(data,'decode_tok_s_user_mean'),format_range(data,'ttft_s',('p50','p95','p99')),
                         format_range(data,'itl_ms',('p50','p95','p99')),num(data,'cache_read_pct')))
        telemetry.append((label,format_range(data,'http_inflight',('avg','p95','max')),
                          format_range(data,'server_decoding',('avg','p95','max')),
                          format_range(data,'client_decoding',('avg','p95','max')),
                          format_range(data,'server_waiting',('avg','p95','max')),
                          num(data,'lane_queue_mean_s',3),format_range(data,'lane_queue',('p95_bucket_upper_s','p99_bucket_upper_s')),
                          num(data,'dspark_accepted_per_round',3),num(data,'dspark_draft_token_accept_pct')))
        if row in current:
            phase = data.get('profiling_completion', {})
            timeout = {True: '有', False: '无'}.get(phase.get('grace_period_timed_out'), '—')
            timing_rows.append((label, num(data, 'client_counted_output_tokens', 0),
                                num(data, 'throughput_window_s'), num(data, 'benchmark_duration_s'),
                                num(data, 'request_span_output_tok_s'), timeout,
                                num(phase, 'cleanup_future_joins', 0)))
            if phase.get('grace_period_timed_out'):
                text = (f'{label} 达到排空时限。Harness 记录 HTTP 已发出 {num(phase,"sent_http",0)} 条、'
                        f'完成 {num(phase,"completed_http",0)} 条、取消 {num(phase,"cancelled_http",0)} 条、'
                        f'错误 {num(phase,"http_errors",0)} 条。')
                if phase.get('cleanup_future_joins'):
                    text += f'回放清理时记录 {num(phase,"cleanup_future_joins",0)} 个尚未清除的 future join。'
                drain_notes.append(f'<p>{escape(text)}</p>')
            coverage = next((obj for obj in row.get('duration_coverage', []) or []
                             if obj.get('phase_name') == 'profiling'), {})
            validity_rows.append((label,status,row.get('harness_exit','—'),
                                  num(coverage,'ttft_ratio',3),
                                  num(coverage,'inter_token_latency_ratio',3),
                                  num(data,'input_tokens_p50',0),num(data,'output_tokens_p50',0),
                                  num(data,'input_tokens_max',0),f'{row.get("benchmark_id") or "—"}'))
        for rank in data.get('rank_resources', []):
            for device in rank.get('nvme', []):
                resources.append((f'{label} / rank {rank["rank"]}',device['device'],num(rank,'min_mem_available_gib'),num(rank,'max_locked_gib'),
                                  num(device,'read_mib_s'),num(device,'write_mib_s'),num(device,'read_await_ms'),
                                  num(device,'write_await_ms'),num(device,'avg_queue_depth',3)))
    with (history_dir / 'separate-workloads.csv').open(newline='') as stream:
        old = csv.reader(stream)
        next(old)
        separate_workload = [list(row_value or '—' for row_value in row) for row in old]
    with (history_dir / 'optimization-notes.csv').open(newline='') as stream:
        optimization_notes = list(csv.reader(stream))[1:]
    with (history_dir / 'storage-and-context.csv').open(newline='') as stream:
        storage_runs = list(csv.reader(stream))[1:]
    latest_comparison = (table(('并发与指标','MiaAI 上游','优化版','相对变化'),comparison)
                         if comparison else '<p>等同并发的两轮正式结果归档后计算。</p>')
    timing_table = table(('配置', '输出 token 数', 'AIPerf 吞吐分母 s', '首请求至末响应 s',
                          '按请求跨度 tok/s', '排空超时', '清理时 future join'), timing_rows)
    same_turn_rows = []
    for row in current:
        cohort = row.get('same_turn_ttft')
        if cohort is None:
            continue
        same_turn_rows.append((f'C{row["clients"]}', num(cohort, 'shared_source_turns', 0),
                               num(cohort, 'equal_input_unique_pairs', 0),
                               format_range(cohort, 'miaai_ttft_s', ('p50', 'p95')),
                               format_range(cohort, 'optimized_ttft_s', ('p50', 'p95')),
                               num(cohort, 'paired_ttft_change_s_p50')))
    same_turn_section = ''
    if same_turn_rows:
        same_turn_section = '<h3>共享 trace 请求子集</h3>' + table(
            ('并发', '重合源请求', '唯一且输入 token 数相同的配对', 'MiaAI TTFT P50/P95 s',
             '优化版 TTFT P50/P95 s', '配对 TTFT 差值中位数 s'), same_turn_rows)
        same_turn_section += ('<p class="muted">按 AgentX 的来源 trace、请求位置和轮次匹配，'
                              '剔除重复 ID 和输入 token 数不同的行。缓存命中和同时运行的请求仍随闭环回放变化。'
                              '差值为优化版减 MiaAI。</p>')
    resource_table = (table(('配置与 rank','NVMe','最低可用统一内存 GiB','峰值 Mlocked GiB','读 MiB/s','写 MiB/s',
                             '读 await ms','写 await ms','平均队列深度'), resources)
                      if resources else '<p>等四 rank 采样归档后列出。</p>')
    rows_table = table(('配置','状态','请求 / 错误','错误率 %','首请求至末响应 s','集群输出 tok/s','每 GB10 tok/s',
                        '端到端交互 P90','纯解码速率均值','TTFT P50/P95/P99 s',
                        'ITL P50/P95/P99 ms','前缀命中 %'),measures)
    telemetry_table = table(('配置','HTTP 在途 均值/P95/峰值','服务端解码 均值/P95/峰值',
                             '客户端解码估计 均值/P95/峰值','服务端等待 均值/P95/峰值',
                             '排队均值 s','排队 P95 / P99 桶上界 s','DSpark 接受 / 轮','DSpark 草稿接受 %'),telemetry)
    archive_table = table(('部署与版本','量化','工作负载','C8 tok/s','C16 tok/s','128K 冷 TTFT s',
                           '128K 输入 tok/s','出处'),separate_workload)
    notes_table = table(('组件','改动','对照','历史实测','结论'),optimization_notes)
    storage_table = table(('组件','试验','实测','口径'),storage_runs)
    million_table = table(('日期与并发', '发送窗口 s', '请求 / 错误', '最大输入 tokens', '整轮输出 tok/s',
                           '切片输出 tok/s', 'TTFT P99 s', 'ITL P99 ms', '前缀命中 %', 'Benchmark ID'),
                          [(f'{row["label_zh"]} C{row["clients"]}', num(row, 'send_window_s', 0),
                            f'{num(row,"request_count",0)} / {num(row,"errors",0)}', num(row, 'input_tokens_max', 0),
                            num(row, 'output_tok_s'), num(row, 'timeslice_output_tok_s'), num(row, 'ttft_s_p99'),
                            num(row, 'itl_ms_p99'), num(row, 'cache_read_pct'), row['benchmark_id']) for row in weka_1m])
    coverage_table = table(('配置','状态','Harness 返回值','TTFT 窗口覆盖','ITL 窗口覆盖',
                            '输入 P50 tokens','输出 P50 tokens','最大输入 tokens','Benchmark ID'), validity_rows)
    validity = '四轮正式采样完成' if len(current) == 4 and all(row['status']=='complete' for row in current) else '配对采样归档中'
    html = f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>四台 DGX Spark 的 DeepSeek-V4.1-Flash AgentX 对照</title>
<style>
:root{{--ink:#152e3a;--muted:#425b65;--accent:#076d58;--rule:#d7e3e5;--wash:#f3f8f7}}
*{{box-sizing:border-box}}body{{margin:0;background:#fdfefd;color:var(--ink);font:16px/1.65 Inter,"PingFang SC","Microsoft YaHei",sans-serif}}
a{{color:#075a4a;text-underline-offset:.18em}}.wrap{{max-width:1320px;padding:0 42px;margin:auto}}
header{{background:#112e38;color:#eef9f5;border-bottom:5px solid #42a58c;padding:52px 0 38px}}header a{{color:#cbf4e5}}
.kicker{{margin:0 0 6px;font-size:13px;letter-spacing:.11em;font-weight:600;color:#aee2d3}}
h1{{font-size:clamp(28px,4.9vw,58px);line-height:1.13;margin:6px 0 16px}}h2{{font-size:clamp(22px,3vw,34px);line-height:1.25;margin:0 0 14px}}
h3{{font-size:20px;margin:8px 0}}header p{{max-width:850px;margin:8px 0}}nav{{display:flex;flex-wrap:wrap;gap:6px 20px;margin-top:22px}}
section{{padding:32px 0;border-bottom:1px solid var(--rule)}}p{{margin:10px 0;max-width:95ch}}
.lede{{font-size:19px;font-weight:600;margin:0 0 22px;border-left:4px solid #3b9a81;padding-left:16px}}
.plotgrid{{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin:22px 0 12px}}figure{{margin:0;border:1px solid var(--rule);border-radius:8px;background:#fff;padding:13px 14px}}
figure img{{width:100%;height:auto;display:block}}figcaption,.muted{{color:var(--muted);font-size:14px}}.scroll{{overflow:auto;width:100%;margin:15px 0;border:1px solid var(--rule);border-radius:6px}}
table{{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums;line-height:1.45}}thead{{background:#e9f3f2}}
th,td{{padding:10px 12px;text-align:left;vertical-align:top;border-bottom:1px solid #e1ebeb}}tr:last-child td,tr:last-child th{{border-bottom:0}}
tbody tr:nth-child(even){{background:#f8fbfa}}tbody th{{font-weight:600;min-width:134px}}td{{min-width:82px}}thead th{{white-space:nowrap}}code{{font-family:"IBM Plex Mono",monospace;font-size:.91em;overflow-wrap:anywhere;background:#edf5f2;border-radius:3px;padding:1px 4px}}
ul,ol{{padding-left:24px}}li{{margin:7px 0;max-width:100ch}}footer{{padding:28px 0;color:var(--muted)}}
@media(max-width:850px){{.wrap{{padding:0 22px}}.plotgrid{{grid-template-columns:1fr}}header{{padding:32px 0 26px}}}}
@media print{{header{{background:white;color:black;border-bottom:2px solid #aaa}}header a,.kicker{{color:#244b3a}}.wrap{{padding:0 14px}}figure,tr{{break-inside:avoid}}nav{{display:none}}}}
</style></head><body>
<header><div class="wrap"><p class="kicker">4 × NVIDIA DGX SPARK · GB10 SM121 · TENSORFOLD TP4</p>
<h1>DeepSeek-V4.1-Flash<br>一小时 AgentX 对照</h1>
<p>徐云鹏 · 深圳河套学院（Shenzhen Loop Area Institute）</p><p>{args.site_date.isoformat()}（北京时间） · {validity}</p>
<nav aria-label="报告目录"><a href="#results">吞吐与交互性</a><a href="#telemetry">真实并发与 I/O</a><a href="#controls">复现条件</a><a href="#archive">历史基线</a><a href="#optimization">优化记录</a><a href="#sources">来源</a></nav></div></header>
<main class="wrap"><section id="results"><h2>吞吐与交互性</h2><p class="lede">{escape(main_result(current))}</p>
<div class="plotgrid"><figure><h3>InferenceX 坐标</h3>{embed_image(x,'第一象限。横轴为 P90 端到端交互速度，纵轴为每台 GB10 的输出吞吐。各点标出配置的 AgentX 客户端数。')}
<figcaption>横轴为 <code>1 / P90(端到端请求秒数 / 输出 token 数)</code>。纵轴为 AIPerf 集群输出吞吐 ÷ 4。星号标出排空超时的轮次。</figcaption></figure>
<figure><h3>纯解码用户速度</h3>{embed_image(y,'横轴为 AIPerf 每请求纯解码速度均值，纵轴为集群总输出吞吐。')}
<figcaption>横轴为按请求计算 <code>1 / ITL</code> 的均值，纵轴沿用 AIPerf 的四机总吞吐。每个请求在横轴均值中权重相同。在线并发取 HTTP 实测数。</figcaption></figure></div>
<p class="muted">实线为本次两套版本。灰色虚线和棕色点为历史运行，版本、负载设置和状态见表。C8/C16 是在线 Agent 数，一个 Agent 可以同时派发多条请求。</p>
{rows_table}<p class="muted">前缀命中百分比来自响应 usage。破折号表示没有该数据。</p>
<h3>吞吐的两个时间分母</h3>{timing_table}
<p>图上保留 AIPerf 的 <code>output_token_throughput</code>，其分母可含最后一条响应结束后的排空等待。用相同的 <code>total_osl</code> 除以首请求至末响应的时间（<code>benchmark_duration</code>），可以量化收尾等待对数据的影响。该重算值也受闭环回放的请求分布影响。</p>{''.join(drain_notes)}
<h3>同并发优化幅度</h3>{latest_comparison}
{same_turn_section}
<h3>正式窗口覆盖率与请求长度</h3>{coverage_table}<p class="muted">Harness 要求两项窗口覆盖率均达到 0.95。请求长度反映闭环回放实际走到的工作量。</p></section>
<section id="telemetry"><h2>真实并发、排队与存储</h2>{telemetry_table}
<p>AIPerf 使用请求起止时间计算 HTTP 在途分布。服务端活跃解码与等待请求以约 2 秒间隔采样，短暂峰值可能落在采样点之间。排队 P99 表示 Prometheus 直方图命中的桶上界。客户端解码估计来自 AIPerf 请求阶段计时。</p>
<h3>四 rank 统一内存与 NVMe</h3>{resource_table}<p class="muted">NVMe 数值来自设备累计计数，覆盖该节点在窗口内的总 I/O。统一内存取 Linux MemAvailable 的采样最低值。Mlocked 统计 Linux 记账的 mlock 页。</p></section>
<section id="controls"><h2>复现条件</h2><ul>
<li>四台 GB10，物理 RoCE 环网。固定 TP4、Ring、4 个 NCCL channels。两版使用同一个本地 NCCL 2.30.7 兼容库和相同 rank 顺序。</li>
<li>模型固定为 NVIDIA <code>DeepSeek-V4.1-Flash-1017-NVFP4</code>，权重修订 <code>480550d349ede47a048eb65a276c5c01a06256e2</code>。服务端上下文 1,048,576、16 个流槽、16,777,216 共享 KV 位置。</li>
<li>上游 MiaAI 镜像从 <code>8ffa67d53ef15bab997399135f85e8b0910f30be</code> 构建，应用其公开 patch series。两版共同开启上游 SSD Engram AIO、prefill yield、pair-sum、quarter HC、owner gather、indexer RB=2 与 row shard。优化版使用两个 prefill chunks 的调度量子，并启用 Engram read-ahead。C8 开 prepass、<code>TF_DS_PASS_MS=2.6,1.35</code>，C16 关闭 prepass。</li>
<li>使用 <code>agentx-harness 1.0.14</code>、Weka 256K trace 修订 <code>8fecd2fc56694469f758f0afbbb6335ad3043740</code>、seed 42、<code>first_turn_prefix</code>。固定流式 chat 和服务端采样默认值 T=1、top-p=1、top-k=20，两版开启 DSpark，保留 trace 原有多轮依赖和子代理扇出。</li>
<li>顺序 MiaAI C8 → 优化版 C8 → MiaAI C16 → 优化版 C16。每轮重启，保留相同的启动烟测和 AgentX 预热流程，使用新建运行态 KV，主动 SSD KV 和学习前缀路径关闭。OS 文件页缓存由系统管理。</li>
<li>每轮 3,600 秒发送窗口，尾部等待预算 900 秒。AgentX 为闭环回放，较快的一方可在一小时内走到更后面的请求，因此完成数和请求长短分布会变化。一档一轮为本地实测点，统计不确定性仍取决于重复试验。</li>
</ul></section>
<section id="archive"><h2>历史基线与适用范围</h2>
<p>12 月 8 日报告的 C8 对照使用 12 月 3 日本地固定镜像和 12 月 7 日归档优化版，均为 MiaAI 派生版。此前的吞吐对比 83.82 → 107.56 tok/s 组合了固定基线的切片和优化版的整轮导出。用两轮相同的整轮口径复算为 81.56 → 107.56 tok/s（+31.9%），使用各自切片跨度复算为 83.82 → 109.84 tok/s（+31.1%）。TTFT P99 为 42.10 → 22.23 秒（−47.3%），ITL P99 为 175.09 → 211.04 毫秒（+20.5%）。第一象限图统一使用整轮吞吐和 InferenceX 的端到端交互指标。</p>
<p>下表列出冷 prefill 和短请求的基线，包括最早的本地 MiaAI NVFP4、上游冷 prefill、EXL3 和 vLLM。C8/C16 吞吐均取自同一行注明的脚本。</p>{archive_table}
<p>在本地 11 月的 NVFP4 记录中，相比首轮 93.79 s，启用五项 prefill 开关后 128K 冷 TTFT 降至 68.32 s（−27.2%），最快归档轮次降至 32.94 s（−64.9%）。最快归档轮次的 90 秒 C8/C16 吞吐分别比首轮高 17.9% 和 26.3%。后续持续复测曾退出。</p>
<h3>其他四机环网方案的公开成绩</h3><ul>
<li><code>spark-ds41f-1209</code>（vLLM，DeepSeek 原版权重）。作者的 Sonar 短请求解码在 T=1、top-p=1 时，C8/C16 为 211.0/277.3 output tok/s。独立源文本 prefill 在 131K/1M 为 10,221/9,671 input tok/s。<a href="https://github.com/christopherowen/spark-ds41f/tree/5a108e99bce702aac12a76c7cbd0da6cbb21e6b9#performance">作者的版本与测试清单</a></li>
<li>Pico v2 Wave 12（自研运行时，作者使用 abliterated 权重及 MXFP4/FP8 路径）。<code>standard_bench</code> 的 thinking-off、T=0、输出上限 512 组，C8/C16 为 392.84/620.77 output tok/s；实际 846,432 输入 token 的冷 prefill 为 14,743.7 input tok/s。<a href="https://github.com/bonellisystems/DeepSeek-V4.1-Flash-Pico-4x-DGX-Spark/tree/fa535b1ea01298999d9050476c53555af44493bf">作者的测试条件和原始结果</a></li>
</ul><p>上述公开成绩采用各自的权重、引擎和工作负载。两种方案的同集群 NVIDIA NVFP4、Weka 256K 一小时 C8/C16 数据缺项，四机方案的总体排名仍待同口径复测。</p>
<h3>历史 Weka 1M 回放</h3>{million_table}<p>12 月 4 日 C8 为一小时正式回放，最长实际输入 500,944 tokens。切片吞吐按所有导出切片覆盖的跨度计算。表中 C16/C32/C48 为 900 秒扫描，C8/C16 的 Weka 1M 上游配对结果尚缺。</p>
<h3>Mooncake SSD 和 1M 窗口验收</h3>{storage_table}<p>MiaAI 上游另有 997,530-token 检索样例和 16 路满长 KV 配置说明。16 路同时灌满的压测数据缺项。<a href="https://github.com/MiaAI-Lab/DeepSeek-V4.1-Flash-1017-4x-DGX-Sparks-TensorFold/tree/8ffa67d53ef15bab997399135f85e8b0910f30be">MiaAI 公开记录</a></p></section>
<section id="optimization"><h2>算子、并行与 SSD 优化记录</h2>
<p>以下条目引用本机前几轮测试。每个对照仅适用于所列工作负载。设备时间线采用 rank 0 采样，核函数驻留占比可以包含重叠。</p>{notes_table}</section>
<section id="sources"><h2>来源与署名</h2><ul>
<li>MiaAI-Lab TensorFold 四机公开 recipe、NVFP4 与作者致谢。 <a href="https://github.com/MiaAI-Lab/DeepSeek-V4.1-Flash-1017-4x-DGX-Sparks-TensorFold/tree/8ffa67d53ef15bab997399135f85e8b0910f30be">上游提交</a></li>
<li>BertholomusAI TensorFold 与 GB10 kernel kit。 <a href="https://github.com/bertholomus/TensorFold/tree/59402086381a42c74d53053443224eec2790b4c5">引擎提交</a> · <a href="https://github.com/bertholomus/deepseek-v4.1-tensorfold-tp4-4xgb10">Kernel kit</a></li>
<li>InferenceX 回放方法和 AIPerf/AgentX 版本。 <a href="https://inferencex.semianalysis.com/infx/agentx/methodology">InferenceX 回放</a> · <a href="https://github.com/SemiAnalysisAI/agentx-harness/tree/18015a2d77a6077bee9750c6929a889d52c7df54">AgentX 1.0.14</a></li>
<li>NVIDIA NVFP4 模型与 SemiAnalysis Weka trace。 <a href="https://huggingface.co/nvidia/DeepSeek-V4.1-Flash-1017-NVFP4/tree/480550d349ede47a048eb65a276c5c01a06256e2">权重修订</a> · <a href="https://huggingface.co/datasets/semianalysisai/cc-traces-weka-062126-256k/tree/8fecd2fc56694469f758f0afbbb6335ad3043740">Trace 修订</a></li>
</ul></section></main><footer class="wrap">徐云鹏 · 深圳河套学院（Shenzhen Loop Area Institute）</footer></body></html>'''
    args.html.parent.mkdir(parents=True, exist_ok=True)
    args.html.write_text(html, encoding='utf-8')
    print(args.html)


if __name__ == '__main__':
    main()
