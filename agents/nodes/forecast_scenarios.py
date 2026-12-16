import re

import numpy as np
import pandas as pd


_UNIT_FIELDS = {"quantity", "qty", "units", "unitssold", "salesquantity", "orderquantity", "soldquantity"}
_NET_FIELDS = {"netsales", "netrevenue", "totalnetrevenue", "totalnetsales"}
_GROSS_FIELDS = {"grosssales", "grossrevenue", "totalgrosssales", "totalgrossrevenue"}
_SALES_FIELDS = _NET_FIELDS | _GROSS_FIELDS | {"sales", "totalsales", "revenue", "totalrevenue", "gmv"}
_RATE_FIELDS = {"discount", "discountrate", "discountpct", "discountpercent", "discountpercentage"}
_PERCENT_FIELDS = {"discountpct", "discountpercent", "discountpercentage"}


def _key(column: str) -> str:
    return re.sub(r"[^a-z0-9]", "", column.casefold().replace("%", "pct"))


def _valid(values: pd.Series, *, positive: bool = False) -> bool:
    return bool(len(values) and np.isfinite(values.to_numpy(dtype=float, na_value=np.nan)).all()
                and (values.gt(0) if positive else values.ge(0)).all())


def forecast_scenario_inputs(history: pd.DataFrame, target: str) -> dict:
    """Identify supported scenario controls from only the forecast's training rows."""
    key = _key(target)
    result = {"volume": False, "price": False, "discount": None}
    amounts = history[target]
    if not _valid(amounts) or not np.isfinite(amounts.sum()) or amounts.sum() <= 0:
        return result
    if key in _UNIT_FIELDS:
        return {**result, "volume": True}
    if key not in _SALES_FIELDS:
        return result

    numeric = {_key(column): column for column in history.select_dtypes(include=[np.number]).columns}
    quantity = next((column for field, column in numeric.items()
                     if field in _UNIT_FIELDS and _valid(history[column], positive=True)), None)
    result.update(volume=quantity is not None, price=quantity is not None)

    rate_field = next((field for field in numeric if field in _RATE_FIELDS), None)
    if rate_field is None:
        return result
    rates = history[numeric[rate_field]]
    if rate_field in _PERCENT_FIELDS:
        rates = rates / 100
    if not _valid(rates) or not rates.lt(1).all():
        return result

    gross = next((history[column] for field, column in numeric.items()
                  if field in _GROSS_FIELDS and _valid(history[column])), None)
    if key in _GROSS_FIELDS or key == "gmv":
        return result
    # Generic sales must reconcile with a gross field before we treat them as net.
    if gross is not None:
        if not np.allclose(amounts, gross * (1 - rates), rtol=1e-5, atol=0.02):
            return result
    elif key in _NET_FIELDS:
        gross = amounts / (1 - rates)
    else:
        return result

    gross_total = float(gross.sum())
    if not np.isfinite(gross_total) or gross_total <= 0:
        return result
    effective_rate = float((gross / gross_total * rates).sum())
    if 0 <= effective_rate < 1:
        result["discount"] = {"baseline_rate": effective_rate}
    return result
