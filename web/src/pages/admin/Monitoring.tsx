import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowUpRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import {
  getAdminActivity, getLlmStatus, getLlmUsage,
  type ActivityBucket, type LLMUsageSummary, type LLMStatus, type IntegrationState,
} from '../../api/generated';
import { Heading, Notice, money, number, refresh, useIntegrations } from './shared';

const metrics = ['tokens', 'cost_usd', 'attempts', 'errors'] as const;
type Metric = typeof metrics[number];
const labels = { tokens: 'Tokens', cost_usd: 'Cost', attempts: 'Attempts', errors: 'Errors' };
const percent = (n: number, d: number) => d ? (100 * n / d).toFixed(1) + '%' : '—';
const stamp = (iso: string, hourly: boolean) => new Date(iso).toLocaleString('en-GB', {
  timeZone: 'UTC', ...(hourly ? { hour: '2-digit', minute: '2-digit' } : { month: 'short', day: 'numeric' }),
});

function Trend({ days, metric }: { days: number; metric: Metric }) {
  const [index, setIndex] = useState<number | null>(null);
  const activity = useQuery({
    ...refresh, queryKey: ['admin', 'activity', days],
    queryFn: ({ signal }) => getAdminActivity({ days }, { signal }),
  });
  const data: ActivityBucket[] = activity.data ?? [];
  if (activity.isError || !data.length) return (
    <Notice loading={activity.isPending} retry={activity.refetch}>Activity chart unavailable.</Notice>
  );
  const peak = Math.max(...data.map(d => d[metric]));
  const current = index === null ? data.length - 1 : Math.min(data.length - 1, index);
  const label = (i: number) => stamp(data[i].start, days === 1);
  const format = metric === 'cost_usd' ? money : number;
  const point = data[current];
  const at = (i: number) => (i + 0.5) / data.length * 100;
  return (
    <div className="adm-plot">
      <div className="adm-plot-label">
        <span>{days === 1 ? 'Hourly' : 'Daily'} · Start (UTC)</span>
        <output>{label(current)} · {format(point[metric])} {metric === 'cost_usd' ? '' : labels[metric].toLowerCase()}</output>
      </div>
      <div className="adm-bars" onPointerLeave={() => setIndex(null)}>
        {data.map((d, i) => (
          <div key={i} className={current === i ? 'is-current' : ''}>
            <span style={{ height: (peak ? d[metric] * 100 / peak : 0) + '%' }} />
          </div>
        ))}
        <input type="range" min={0} max={data.length - 1} value={current}
          aria-label={labels[metric] + ' by interval'}
          aria-valuetext={label(current) + ' UTC, ' + format(point[metric])}
          onChange={e => setIndex(Number(e.target.value))}
          onPointerMove={e => {
            const box = e.currentTarget.getBoundingClientRect();
            setIndex(Math.max(0, Math.min(data.length - 1,
              Math.floor((e.clientX - box.left) / box.width * data.length))));
          }}
          onBlur={() => setIndex(null)} />
        {peak === 0 && <p>No {labels[metric].toLowerCase()} recorded in this period</p>}
      </div>
      <div className="adm-axis" aria-hidden>
        {data.map((d, i) => <span key={i} style={{ left: at(i) + '%' }}>{label(i)}</span>)}
      </div>
    </div>
  );
}

function Meter({ used, limit }: { used: number; limit: number }) {
  const progress = limit > 0 ? Math.min(1, Math.max(0, used / limit)) : 0;
  return <div className="adm-meter">
    <svg viewBox="0 0 280 145" aria-hidden="true">
      {Array.from({ length: 61 }, (_, i) => (
        <line key={i} x1="140" y1="7" x2="140" y2={i % 5 ? 23 : 32}
          transform={'rotate(' + (i * 3 - 90) + ' 140 140)'}
          stroke={i < Math.round(progress * 61) ? 'var(--lime)' : '#ffffff38'} strokeWidth="2.8" />
      ))}
    </svg>
    <div>
      <strong>{money(Math.max(limit - used, 0))}</strong>
      <span>{used > limit ? 'Budget exceeded' : 'Remaining today'}</span>
    </div>
  </div>;
}

function Budget({ status, config }: { status: LLMStatus; config?: IntegrationState }) {
  const used = status.budget.current_cost;
  const row = (value: number, cap?: number | null) => number(value) + (cap != null ? ' / ' + number(cap) : '');
  return <aside className="adm-budget">
    <span className="tiny-label">DAILY BUDGET</span>
    {config && used != null ? <Meter used={used} limit={config.daily_budget_usd} /> :
      <p>Daily limit unavailable</p>}
    <dl className="adm-pairs">
      <div><dt>Spent</dt><dd>{money(used)}{config && ' / ' + money(config.daily_budget_usd)}</dd></div>
      <div><dt>Requests</dt><dd>{row(status.budget.requests_today, config?.daily_request_limit)}</dd></div>
      <div><dt>Tokens</dt><dd>{row(status.budget.tokens_today, config?.daily_token_limit)}</dd></div>
    </dl>
    <small>Today’s counters for this server process.</small>
  </aside>;
}

function Usage({ summary }: { summary: LLMUsageSummary }) {
  const { attempts, errors, estimated_attempts: estimated } = summary;
  return <section className="adm-summary">
    <h2>Request breakdown</h2>
    <dl className="adm-pairs">
      <div><dt>Requests</dt><dd>{number(summary.requests)}</dd></div>
      <div><dt>Input / output tokens</dt><dd>{number(summary.tokens_in)} / {number(summary.tokens_out)}</dd></div>
      <div><dt>Failed attempts</dt><dd>{number(errors)} of {number(attempts)} · {percent(errors, attempts)}</dd></div>
      {Object.entries(summary.by_provider).map(([key, value]) =>
        <div key={key}><dt>{key === 'groq' ? 'Groq' : 'Ollama'} attempts</dt><dd>{number(value)} · {percent(value, attempts)}</dd></div>
      )}
    </dl>
    {estimated > 0 && <small>{number(estimated)} attempts have estimated tokens or missing costs.</small>}
  </section>;
}

export function Monitoring() {
  const [days, setDays] = useState(7);
  const [metric, setMetric] = useState<Metric>('tokens');
  const config = useIntegrations();
  const status = useQuery({
    ...refresh, queryKey: ['admin', 'status'], queryFn: ({ signal }) => getLlmStatus({ signal }),
  });
  const usage = useQuery({
    ...refresh, queryKey: ['admin', 'usage', days], queryFn: ({ signal }) => getLlmUsage({ days }, { signal }),
  });
  const summary = usage.data;
  const runtime = status.data;
  const totals = summary && {
    tokens: summary.tokens_in + summary.tokens_out, cost_usd: summary.cost_usd,
    attempts: summary.attempts, errors: summary.errors,
  };
  return <>
    <Heading title="AI" accent="monitoring">
      <div className="adm-period" role="group" aria-label="Usage period">
        {[1, 7, 30].map(n => <button key={n} type="button" aria-pressed={n === days}
          onClick={() => setDays(n)}>{n === 1 ? '24 hours' : n + ' days'}</button>)}
      </div>
    </Heading>
    <div className="adm-columns">
      <section className="adm-chart" aria-label="AI activity">
        {totals && !usage.isError ? <>
          <div className="adm-metrics" role="group" aria-label="Chart metric">
            {metrics.map(m => <button key={m} aria-pressed={metric === m} onClick={() => setMetric(m)}>
              <span>{labels[m]}</span>
              <strong>{m === 'cost_usd' ? money(totals[m]) : number(totals[m])}</strong>
            </button>)}
          </div>
          <Trend key={days} days={days} metric={metric} />
        </> : <Notice loading={usage.isPending} retry={usage.refetch}>Usage history unavailable.</Notice>}
      </section>
      {runtime && !status.isError ? <Budget status={runtime} config={config.data} /> :
        <Notice loading={status.isPending} retry={status.refetch}>Live AI status unavailable.</Notice>}
    </div>
    <div className="adm-columns adm-lower">
      {summary && !usage.isError ? <Usage summary={summary} /> : <div />}
      {runtime && !status.isError && <section>
        <h2>Model settings</h2>
        <dl className="adm-pairs">
          {[runtime.primary_provider, ...runtime.fallback_providers].map((provider, i) =>
            <div key={provider}><dt>{i ? 'Fallback' : 'Primary'} · {provider}</dt><dd>{runtime.models[provider]}</dd></div>
          )}
          <div><dt>Requests per minute</dt><dd>{runtime.rate_limit_rpm || 'Unlimited'}</dd></div>
          <div><dt>Prompt limit</dt><dd>{number(runtime.max_prompt_tokens)} tokens</dd></div>
          <div><dt>Concurrent per batch</dt><dd>{runtime.max_concurrent}</dd></div>
        </dl>
        <Link className="text-link" to="/admin/integrations">Integration settings <ArrowUpRight size={16} /></Link>
      </section>}
    </div>
  </>;
}
