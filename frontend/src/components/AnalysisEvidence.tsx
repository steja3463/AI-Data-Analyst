import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import type { AnalysisResponse } from '../api';

type Row = Record<string, unknown>;

function supportingRow(value: string, rows: Row[]): number | null {
  const number = value.trim().match(/^([+-]?)[$€£₹]?([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(%)?$/);
  if (!number) return null;
  const target = Number((number[1] + number[2]).replaceAll(',', ''));
  if (!Number.isFinite(target)) return null;
  const precision = number[2].split('.')[1]?.length ?? 0;
  const tolerance = 0.5 / 10 ** precision;
  const matches = rows.flatMap((row, index) => Object.entries(row).some(([field, cell]) =>
    typeof cell === 'number' &&
    Math.abs(cell - target) < tolerance &&
    (!number[3] || /percent|pct|share|margin|rate/i.test(field))
  ) ? [index] : []);
  return matches.length === 1 ? matches[0] : null;
}

const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 8 });
const dateLabel = (from?: string | null, to?: string | null) =>
  from && to ? (from === to ? from : `${from} through ${to}`) : (from || to || 'Unavailable');

export default function AnalysisEvidence({ analysis, children }: {
  analysis: AnalysisResponse;
  children: (linkEvidence?: (value: string) => ReactNode) => ReactNode;
}) {
  const panelId = useId();
  const panel = useRef<HTMLElement>(null);
  const selectedRow = useRef<HTMLTableRowElement>(null);
  const [selection, setSelection] = useState<{ row: number | null; metric?: number } | null>(null);
  const evidence = analysis.analysis_evidence;
  const rows: Row[] = analysis.verified_table ?? [];
  const headlineMetrics = evidence?.headline_metrics ?? [];
  const canShow = !analysis.guardrail_blocked && !analysis.response_refused &&
    Boolean(evidence || rows.length);
  const visible = selection !== null && canShow;
  const columns = [...new Set(rows.flatMap(Object.keys))];

  useEffect(() => {
    if (visible) (selectedRow.current ?? panel.current)?.focus();
  }, [visible, selection]);

  const linkEvidence = (value: string) => {
    const row = supportingRow(value, rows);
    const metric = row === null ? supportingRow(value, headlineMetrics) : null;
    return row === null && metric === null ? value : (
      <button type="button" aria-controls={panelId} aria-expanded={visible} aria-label={`View evidence for ${value}`}
        className="cursor-pointer text-inherit underline decoration-[var(--accent)] decoration-dotted underline-offset-4"
        onClick={() => setSelection({ row, metric: metric ?? undefined })}>{value}</button>
    );
  };
  const source = evidence?.source;

  return <>
    {children(canShow ? linkEvidence : undefined)}
    {canShow && <button type="button" className="ai-chat-action" aria-controls={panelId} aria-expanded={visible}
      onClick={() => setSelection(visible ? null : { row: null })}>{visible ? 'Hide evidence' : 'View evidence'}</button>}
    {visible && <section id={panelId} ref={panel} tabIndex={-1} aria-label="Analysis evidence"
      className="space-y-4 rounded-xl border border-[var(--line)] bg-[var(--surface-raised)] p-4">
      <h4 className="text-sm font-semibold">Analysis evidence</h4>
      <dl className="grid gap-3 text-xs sm:grid-cols-2">
        <div><dt className="text-[var(--muted)]">Source used for this answer</dt>
          <dd className="break-words font-medium">{source?.filename || analysis.dataset_name || 'Saved dataset'}
            {source?.version != null && ` · Version ${source.version}`}</dd></div>
        {source?.uploaded_at && <div><dt className="text-[var(--muted)]">Uploaded</dt>
          <dd>{new Date(source.uploaded_at).toLocaleString()}</dd></div>}
        {source?.date_coverage && <div><dt className="text-[var(--muted)]">{source.date_coverage.column.replaceAll('_', ' ')} coverage</dt>
          <dd>{dateLabel(source.date_coverage.start, source.date_coverage.end)}</dd></div>}
        {(evidence?.focus || analysis.active_focus) && <div><dt className="text-[var(--muted)]">Analysis focus</dt>
          <dd>{evidence?.focus || analysis.active_focus}</dd></div>}
        {evidence?.forecast_period && <div><dt className="text-[var(--muted)]">Forecast periods</dt>
          <dd>{dateLabel(evidence.forecast_period.start, evidence.forecast_period.end)}</dd></div>}
        {evidence?.training_end && <div><dt className="text-[var(--muted)]">Forecast trained through</dt>
          <dd>{evidence.training_end}</dd></div>}
        {(evidence?.dashboard_period?.start || evidence?.dashboard_period?.end) && <div><dt className="text-[var(--muted)]">Dashboard dates at answer time</dt>
          <dd>{dateLabel(evidence.dashboard_period.start, evidence.dashboard_period.end)}</dd></div>}
        {Object.entries(evidence?.dashboard_filters ?? {}).map(([key, value]) =>
          <div key={key}><dt className="text-[var(--muted)]">{key}</dt><dd>{value}</dd></div>)}
      </dl>
      {!source && <p className="text-xs text-[var(--muted)]">This saved answer predates versioned evidence. The stored results are shown below.</p>}
      {headlineMetrics.length > 0 && <table className="w-full text-left text-xs tabular-nums">
        <caption className="py-2 text-left font-semibold">Calculated headline metrics</caption>
        <tbody>{headlineMetrics.map(({ label, value }, index) => <tr key={index}
          tabIndex={selection.metric === index ? -1 : undefined} ref={selection.metric === index ? selectedRow : undefined}
          className={`border-t border-[var(--line)] ${selection.metric === index ? 'bg-[var(--accent-soft)]' : ''}`}>
          <th className="p-2 font-medium" scope="row">{label}</th>
          <td className="p-2">{value == null ? 'Unavailable' : format.format(value)}</td>
        </tr>)}</tbody>
      </table>}
      {rows.length > 0 && <div className="overflow-x-auto rounded-lg border border-[var(--line)]">
        <table className="w-full text-left text-xs tabular-nums">
          <caption className="p-2 text-left font-semibold">Supporting results · {rows.length} rows</caption>
          <thead><tr>{columns.map((column) => <th key={column} scope="col" className="px-3 py-2">{column}</th>)}</tr></thead>
          <tbody>{rows.map((row, index) => <tr key={index} tabIndex={selection.row === index ? -1 : undefined}
            ref={selection.row === index ? selectedRow : undefined}
            className={`border-t border-[var(--line)] ${selection.row === index ? 'bg-[var(--accent-soft)]' : ''}`}>
            {columns.map((column) => <td key={column} className="px-3 py-2">{typeof row[column] === 'number' ? format.format(row[column]) : String(row[column] ?? '')}</td>)}
          </tr>)}</tbody>
        </table>
      </div>}
      {evidence?.metric_definitions.map((definition, index) => <div key={index} className="text-xs">
        <p className="font-semibold">{definition.label}</p><p>{definition.expression}</p>
      </div>)}
      {evidence?.queries.map((query, index) => <details key={index} className="rounded-lg border border-[var(--line)] p-3 text-xs">
        <summary className="cursor-pointer font-semibold">{query.label}</summary>
        {query.date_bounds.length > 0 && <p className="mt-2">Date bounds used in the query {query.date_bounds.join(', ')}</p>}
        {query.filters.length > 0 && <ul className="mt-2 space-y-1">{query.filters.map((filter) => <li key={filter} className="break-words">Filter · {filter}</li>)}</ul>}
        {query.metrics.length > 0 && <dl className="mt-2 grid gap-1">{query.metrics.map((metric, position) => <div key={position}>
          <dt className="font-medium">{metric.label}</dt><dd className="break-words font-mono">{metric.expression}</dd>
        </div>)}</dl>}
        <pre className="mt-3 whitespace-pre-wrap break-words rounded-md bg-[var(--surface)] p-2">{query.sql}</pre>
      </details>)}
    </section>}
  </>;
}
