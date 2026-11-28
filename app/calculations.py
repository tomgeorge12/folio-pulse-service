from datetime import date
from decimal import Decimal
from math import exp, isfinite, log1p

from .models import Transaction, Valuation


def _xnpv(rate: float, flows: list[tuple[date, float]]) -> float:
    first_date = flows[0][0]
    total = 0.0
    for flow_date, amount in flows:
        years = (flow_date - first_date).days / 365.0
        exponent = -years * log1p(rate)
        discounted = 0.0 if exponent < -745 else exp(exponent)
        total += amount * discounted
    return total


def calculate_xirr(
    transactions: list[Transaction], terminal_value: Decimal, valuation_date: date
) -> float | None:
    """Return annualized dated cash-flow return, or None when no root is found."""
    by_date: dict[date, float] = {}
    for transaction in transactions:
        amount = float(transaction.amount)
        # Investor perspective: investments are outflows; withdrawals are inflows.
        signed_amount = -amount if transaction.type == "invest" else amount
        by_date[transaction.date] = by_date.get(transaction.date, 0.0) + signed_amount
    by_date[valuation_date] = by_date.get(valuation_date, 0.0) + float(terminal_value)
    flows = sorted((day, amount) for day, amount in by_date.items() if amount != 0)

    if not flows or not any(amount < 0 for _, amount in flows) or not any(
        amount > 0 for _, amount in flows
    ):
        return None

    low, high = -0.9999, 1.0
    try:
        low_value, high_value = _xnpv(low, flows), _xnpv(high, flows)
        while isfinite(low_value) and isfinite(high_value) and low_value * high_value > 0 and high < 1_000_000:
            high = high * 2 + 1
            high_value = _xnpv(high, flows)
    except (OverflowError, ValueError):
        return None
    if not isfinite(low_value) or not isfinite(high_value) or low_value * high_value > 0:
        return None

    for _ in range(160):
        middle = (low + high) / 2
        try:
            middle_value = _xnpv(middle, flows)
        except (OverflowError, ValueError):
            return None
        if not isfinite(middle_value):
            return None
        if abs(middle_value) < 1e-8 or high - low < 1e-10:
            return middle
        if (middle_value > 0) == (low_value > 0):
            low, low_value = middle, middle_value
        else:
            high = middle
    return (low + high) / 2


def _invested_through(transactions: list[Transaction], through_date: date) -> Decimal:
    return sum(
        (
            item.amount if item.type == "invest" else -item.amount
            for item in transactions
            if item.date <= through_date
        ),
        start=Decimal("0"),
    )


def calculate_account_snapshots(
    transactions: list[Transaction], valuations: list[Valuation]
) -> list[dict[str, Decimal | float | date | None]]:
    """Calculate workbook-style performance measures at every valuation date.

    A valuation is the point-in-time account value. Transactions on that date are
    included in invested capital and XIRR cash flows. Period change is unavailable
    for the first snapshot because there is no previous valuation to compare.
    """
    ordered_transactions = sorted(transactions, key=lambda item: (item.date, str(item.id)))
    ordered_valuations = sorted(valuations, key=lambda item: item.date)
    snapshots: list[dict[str, Decimal | float | date | None]] = []
    previous_gain: Decimal | None = None
    previous_value: Decimal | None = None

    for valuation in ordered_valuations:
        total_invested = _invested_through(ordered_transactions, valuation.date)
        total_gain = valuation.total_value - total_invested
        change_in_gain = total_gain - previous_gain if previous_gain is not None else None
        snapshots.append(
            {
                "valuation_date": valuation.date,
                "total_invested": total_invested,
                "total_value": valuation.total_value,
                "total_gain": total_gain,
                "total_gain_percent": (
                    float(total_gain / total_invested) if total_invested != 0 else None
                ),
                "change_in_gain": change_in_gain,
                "change_in_gain_percent": (
                    float(change_in_gain / previous_value)
                    if change_in_gain is not None and previous_value not in (None, Decimal("0"))
                    else None
                ),
                "xirr": calculate_xirr(
                    [item for item in ordered_transactions if item.date <= valuation.date],
                    valuation.total_value,
                    valuation.date,
                ),
            }
        )
        previous_gain = total_gain
        previous_value = valuation.total_value

    return snapshots


def calculate_account_metrics(
    transactions: list[Transaction], valuations: list[Valuation]
) -> dict[str, Decimal | float | date | None]:
    """Return the latest account measures, using the same snapshot logic as history."""
    ordered_transactions = sorted(transactions, key=lambda item: item.date)
    ordered_valuations = sorted(valuations, key=lambda item: item.date)
    snapshots = calculate_account_snapshots(ordered_transactions, ordered_valuations)
    if not snapshots:
        return {
            "total_invested": _invested_through(ordered_transactions, date.max),
            "total_value": None,
            "total_gain": None,
            "total_gain_percent": None,
            "change_in_gain": None,
            "change_in_gain_percent": None,
            "xirr": None,
            "valuation_date": None,
        }

    latest = snapshots[-1]
    return {
        **latest,
        "valuation_date": latest["valuation_date"],
    }
