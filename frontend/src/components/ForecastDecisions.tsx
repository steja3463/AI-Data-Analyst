import { useId, useState } from 'react';
import { SlidersHorizontal } from 'lucide-react';
import type { ForecastPoint, ForecastResult } from '../api';
import { forecastScenarioFactor, SCENARIO_BASELINE, type ScenarioChanges } from '../forecastScenario';
import Chart from './Chart';

const amount = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const signed = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2, signDisplay: 'exceptZero' });
const show = (value?: number | null) => value == null ? 'Unavailable' : amount.format(value);

function isPeriod(row: NonNullable<ForecastResult['forecast']>[number]): row is ForecastPoint {
  return 'period' in row && [row.forecast, row.lower_95, row.upper_95].every(Number.isFinite);
}

function ForecastSeries({ forecast, dark }: { forecast: ForecastResult; dark: boolean }) {
  const [changes, setChanges] = useState<ScenarioChanges>(SCENARIO_BASELINE);
  const periods = (forecast.forecast ?? []).filter(isPeriod);
  if (!periods.length) return null;

  const inputs = forecast.scenario_inputs;
  const metric = forecast.target_metric?.replaceAll('_', ' ') || 'forecast metric';
  const discount = inputs?.discount?.baseline_rate;
  const controls = [
    { key: 'price', title: 'Unit price', unit: '%', supported: inputs?.price, min: -50, max: 50 },
    { key: 'volume', title: 'Units sold', unit: '%', supported: inputs?.volume, min: -50, max: 50 },
    {
      key: 'discount', title: 'Discount rate', unit: ' pp', supported: discount != null,
      min: discount == null ? 0 : -Math.min(50, Math.floor(discount * 1000) / 10),
      max: discount == null ? 0 : Math.min(50, Math.floor((1 - discount) * 1000) / 10),
    },
  ] as const;
  const availableControls = controls.filter((control) => control.supported);
  const factor = forecastScenarioFactor(changes, inputs);
  const hasChanges = availableControls.some(({ key }) => changes[key] !== 0);
  const baseline = forecast.projected_total ?? periods.reduce((total, row) => total + row.forecast, 0);
  const delta = baseline * (factor - 1);
  const scenario = baseline * factor;
  const priceAndDiscountFactor = forecastScenarioFactor({ ...changes, volume: 0 }, inputs);
  const breakEvenVolume = priceAndDiscountFactor > 0 ? (1 / priceAndDiscountFactor - 1) * 100 : null;
  const x = periods.map((row) => row.period);

  return <>
    <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
      <div className="rounded-xl bg-[var(--accent-soft)] p-3">
        <dt className="text-xs text-[var(--muted)]">Baseline total</dt>
        <dd className="mt-1 break-words text-lg font-semibold">{show(baseline)}</dd>
      </div>
      <div className="rounded-xl bg-[var(--surface-raised)] p-3">
        <dt className="text-xs text-[var(--muted)]">Backtest MAE</dt>
        <dd className="mt-1 text-lg font-semibold">{show(forecast.mae)}</dd>
      </div>
      <div className="rounded-xl bg-[var(--surface-raised)] p-3">
        <dt className="text-xs text-[var(--muted)]">Last-value MAE</dt>
        <dd className="mt-1 text-lg font-semibold">{show(forecast.baseline_mae)}</dd>
      </div>
      <div className="rounded-xl bg-[var(--surface-raised)] p-3">
        <dt className="text-xs text-[var(--muted)]">Backtest WAPE</dt>
        <dd className="mt-1 text-lg font-semibold">{forecast.wape_pct == null ? 'Unavailable' : `${show(forecast.wape_pct)}%`}</dd>
      </div>
    </dl>
    <div className="space-y-1 text-xs leading-relaxed text-[var(--muted)]">
      <p>MAE is the average absolute miss in the units of {metric}. WAPE expresses total absolute error relative to the size of the observed totals.</p>
      {forecast.last_training_period && <p>
        Trained through {forecast.last_training_period}
        {forecast.backtest_windows != null && ` · ${forecast.backtest_windows} rolling test windows`}
        {forecast.backtest_error_count != null && ` · ${forecast.backtest_error_count} tested predictions`}.
      </p>}
      {forecast.last_training_period && forecast.last_observed_period && forecast.last_training_period !== forecast.last_observed_period &&
        <p>The final observed period was incomplete and was excluded from training.</p>}
      <p>{forecast.interval_note ?? 'The per-period range is an estimate based on historical forecast errors.'}</p>
      {forecast.low_confidence && <p className="font-medium text-[var(--ink-secondary)]">
        Use caution with this forecast.
        {(forecast.missing_metric_records ?? 0) > 0 && ` ${show(forecast.missing_metric_records)} training records had missing metric values.`}
        {forecast.backtest_horizon_periods != null && forecast.backtest_horizon_periods < periods.length && ' The requested horizon extends beyond the backtest.'}
        {forecast.wape_pct != null && forecast.wape_pct > 30 && ' Historical weighted error exceeded 30%.'}
      </p>}
      {forecast.historical_projection && <p>These dates have passed. Use more recent records for forward planning.</p>}
    </div>

    {availableControls.length > 0 ? <div className="space-y-4 rounded-xl border border-[var(--line)] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-semibold">What-if scenario</h4>
        <button type="button" className="ai-chat-action" disabled={!hasChanges} onClick={() => setChanges(SCENARIO_BASELINE)}>Reset assumptions</button>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        {availableControls.map(({ key, title, unit, min, max }) => <label key={key} className="grid gap-1 rounded-lg bg-[var(--surface-raised)] p-3 text-xs font-medium">
          <span className="flex justify-between gap-2">{title} <span className="tabular-nums text-[var(--accent)]">{signed.format(changes[key])}{unit}</span></span>
          <input className="w-full accent-[var(--accent)]" type="range" min={min} max={max} step={key === 'discount' ? 0.1 : 1} value={changes[key]}
            aria-valuetext={`${signed.format(changes[key])} ${key === 'discount' ? 'percentage points' : 'percent'}`}
            onChange={(event) => setChanges((current) => ({ ...current, [key]: event.target.valueAsNumber }))} />
        </label>)}
      </div>
      <p className="text-xs leading-relaxed text-[var(--muted)]">
        Applies the same changes in every forecast period. Product mix stays fixed. Any demand response must be entered as a volume assumption.
        {discount != null && ` The historical discount rate was ${amount.format(discount * 100)}% of gross sales.`}
      </p>
      {availableControls.length < controls.length && <p className="text-xs text-[var(--muted)]">
        Controls requiring more data include {controls.filter((control) => !control.supported).map((control) => control.title.toLowerCase()).join(', ')}.
        Price and revenue-volume changes require usable sales and quantity records. Discount changes require identifiable net sales and a valid discount rate.
      </p>}
      <div className="grid grid-cols-2 gap-3" aria-live="polite">
        <div><p className="text-xs text-[var(--muted)]">Scenario total</p><p className="break-words text-lg font-semibold">{show(scenario)}</p></div>
        <div>
          <p className="text-xs text-[var(--muted)]">Change vs. baseline</p>
          <p className="break-words text-lg font-semibold">
            {signed.format(delta)}{baseline > 0 && ` (${signed.format((factor - 1) * 100)}%)`}
          </p>
        </div>
      </div>
      {inputs?.volume && baseline > 0 && priceAndDiscountFactor !== 1 && (
        <p className="rounded-lg bg-[var(--accent-soft)] p-3 text-xs leading-relaxed">
          {breakEvenVolume == null
            ? 'The assumed price and discount leave no sales per unit. Matching the baseline through volume alone is impossible.'
            : <>Units would need to change by <strong>{signed.format(breakEvenVolume)}%</strong> to match baseline sales at the assumed price and discount.</>}
        </p>
      )}
      {hasChanges && <Chart
        data={[
          { x, y: periods.map((row) => row.forecast), type: 'scatter', mode: 'lines+markers', name: 'Baseline', line: { color: dark ? '#94a3b8' : '#475569', dash: 'dash' } },
          { x, y: periods.map((row) => row.forecast * factor), type: 'scatter', mode: 'lines+markers', name: 'What-if scenario', line: { color: dark ? '#a5b4fc' : '#4f46e5' } },
        ]}
        layout={{ autosize: true, margin: { t: 15, r: 12, b: 55, l: 55 }, legend: { orientation: 'h' },
          paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
          font: { color: dark ? '#cbd5e1' : '#334155', size: 11 },
          yaxis: { gridcolor: dark ? '#334155' : '#e2e8f0' }, xaxis: { type: 'category' } }}
        config={{ displayModeBar: false, responsive: true }}
        style={{ width: '100%', height: '250px' }}
        useResizeHandler
      />}
    </div> : <p className="text-xs text-[var(--muted)]">
      {inputs ? 'Price, discount, and volume scenarios require compatible sales, quantity, or discount records for this forecast.' : 'Run a new forecast to check which scenario controls your dataset supports.'}
    </p>}

    <details className="rounded-xl border border-[var(--line)] p-3">
      <summary className="cursor-pointer text-sm font-medium">Forecast range by period</summary>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full whitespace-nowrap text-left text-xs tabular-nums">
          <thead className="text-[var(--muted)]"><tr>
            {['Period', 'Lower estimate', 'Baseline', 'Upper estimate', ...(hasChanges ? ['Scenario'] : [])].map((label) =>
              <th key={label} scope="col" className="px-2 py-1.5">{label}</th>)}
          </tr></thead>
          <tbody>{periods.map((row) => <tr key={row.period} className="border-t border-[var(--line)]">
            <th scope="row" className="px-2 py-1.5 font-medium">{row.period}</th>
            <td className="px-2 py-1.5">{show(row.lower_95)}</td>
            <td className="px-2 py-1.5 font-semibold">{show(row.forecast)}</td>
            <td className="px-2 py-1.5">{show(row.upper_95)}</td>
            {hasChanges && <td className="px-2 py-1.5">{show(row.forecast * factor)}</td>}
          </tr>)}</tbody>
        </table>
      </div>
    </details>
  </>;
}

export default function ForecastDecisions({ forecast, dark }: { forecast: ForecastResult; dark: boolean }) {
  const headingId = useId();
  const [groupIndex, setGroupIndex] = useState(0);
  const groups = forecast.group_forecasts ?? [];
  const selected = groups[groupIndex] ?? forecast;
  if (!(selected.forecast ?? []).some(isPeriod)) return null;
  return (
    <section aria-labelledby={headingId} className="space-y-4 rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-2xs sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id={headingId} className="flex items-center gap-2 text-lg font-semibold">
          <SlidersHorizontal aria-hidden="true" size={18} className="text-[var(--accent)]" /> Forecast planning
        </h3>
        {groups.length > 0 && <label className="flex items-center gap-2 text-xs text-[var(--muted)]">
          Forecast group
          <select className="max-w-[15rem] rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 py-1.5 text-[var(--ink)]" value={groupIndex}
            onChange={(event) => setGroupIndex(Number(event.target.value))}>
            {groups.map((group, index) => <option key={index} value={index}>{group.group}</option>)}
          </select>
        </label>}
      </div>
      <ForecastSeries key={groupIndex} forecast={selected} dark={dark} />
    </section>
  );
}
