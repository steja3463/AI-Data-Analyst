import type { ForecastScenarioInputs } from './api';

export const SCENARIO_BASELINE = { price: 0, volume: 0, discount: 0 };
export type ScenarioChanges = typeof SCENARIO_BASELINE;

export function forecastScenarioFactor(changes: ScenarioChanges, available?: ForecastScenarioInputs) {
  const price = available?.price ? 1 + changes.price / 100 : 1;
  const units = available?.volume ? 1 + changes.volume / 100 : 1;
  const discount = available?.discount;
  const discountFactor = discount
    ? (1 - Math.min(1, Math.max(0, discount.baseline_rate + changes.discount / 100))) / (1 - discount.baseline_rate)
    : 1;
  return price * units * discountFactor;
}
