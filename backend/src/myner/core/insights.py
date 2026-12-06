"""Deterministic read-model for the iOS 'Your Money' overview charts (no LLM required at read time).

Computes three complementary series directly from `agent.db` (`bank_balances`, `bank_transactions`)
and the optional `GlanceStore` forecast:
  1. `runway`    — 14-day booked balance history + projected path to next payday with bill step-downs
  2. `pace`      — cumulative everyday spending pace vs. historical 3-cycle average (or 12-week bars for 90d)
  3. `breakdown` — fixed bills vs. everyday categories with usual-spend deltas and top payees
"""

from __future__ import annotations

import calendar
import sqlite3
import statistics
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from myner.core.product import expected_payday

Period = Literal["cycle", "30d", "90d"]

FIXED_CATEGORIES = {"rent", "subscription", "subscriptions", "utilities", "bank_fee", "bank_fees", "insurance", "loan"}
INCOME_CATEGORIES = {"salary", "income"}
# Money moved between the user's own pots (parser kinds): not spending, not income.
MOVE_CATEGORIES = {"internal", "savings", "investment", "exchange", "topup"}

CATEGORY_META: dict[str, tuple[str, str, Literal["fixed", "everyday"]]] = {
    "rent": ("rent", "Rent & housing", "fixed"),
    "subscription": ("subscriptions", "Subscriptions", "fixed"),
    "subscriptions": ("subscriptions", "Subscriptions", "fixed"),
    "utilities": ("utilities", "Utilities & internet", "fixed"),
    "bank_fee": ("bank_fees", "Bank fees", "fixed"),
    "bank_fees": ("bank_fees", "Bank fees", "fixed"),
    "groceries": ("groceries", "Groceries", "everyday"),
    "takeaway": ("takeaway", "Takeaway & dining", "everyday"),
    "dining": ("takeaway", "Takeaway & dining", "everyday"),
    "transport": ("transport", "Transport", "everyday"),
    "shopping": ("shopping", "Shopping", "everyday"),
}


class UpcomingBill(BaseModel):
    date: str
    counterparty: str
    amount: float


class RunwayPoint(BaseModel):
    date: str
    balance: float
    projected: bool = False
    low: float | None = None
    high: float | None = None
    event: str | None = None


class RunwaySeries(BaseModel):
    currency: str = "EUR"
    current_balance: float = 0.0
    safe_to_spend: float | None = None
    low: float | None = None
    high: float | None = None
    payday: str | None = None
    days_to_payday: int | None = None
    history: list[RunwayPoint] = Field(default_factory=list)
    projection: list[RunwayPoint] = Field(default_factory=list)
    upcoming_bills: list[UpcomingBill] = Field(default_factory=list)


class PacePoint(BaseModel):
    day: int
    date: str
    label: str
    actual: float | None = None
    usual: float = 0.0


class PaceSeries(BaseModel):
    bucket_kind: Literal["daily_cumulative", "weekly"] = "daily_cumulative"
    period_label: str = "This cycle"
    spent_so_far: float = 0.0
    usual_at_this_point: float | None = None
    delta: float | None = None
    points: list[PacePoint] = Field(default_factory=list)


class MerchantTotal(BaseModel):
    name: str
    amount: float
    count: int


class CategorySlice(BaseModel):
    key: str
    label: str
    kind: Literal["fixed", "everyday"]
    amount: float
    share: float
    usual_amount: float | None = None
    delta: float | None = None
    top_merchants: list[MerchantTotal] = Field(default_factory=list)


class CategoryBreakdown(BaseModel):
    period_label: str = "This cycle"
    total_spent: float = 0.0
    fixed_total: float = 0.0
    everyday_total: float = 0.0
    categories: list[CategorySlice] = Field(default_factory=list)


class MoneyInsights(BaseModel):
    period: Period = "cycle"
    currency: str = "EUR"
    other_currencies: list[str] = Field(default_factory=list)  # accounts left out: one currency per chart
    as_of: str
    has_data: bool = False
    paused: bool = False
    runway: RunwaySeries = Field(default_factory=RunwaySeries)
    pace: PaceSeries = Field(default_factory=PaceSeries)
    breakdown: CategoryBreakdown = Field(default_factory=CategoryBreakdown)


class _TxnRow:
    __slots__ = ("booking_date", "amount", "currency", "counterparty", "category")

    def __init__(self, booking_date: date, amount: float, currency: str, counterparty: str, category: str) -> None:
        self.booking_date = booking_date
        self.amount = amount
        self.currency = currency
        self.counterparty = counterparty
        self.category = category


STOPPED_AFTER_DAYS = 45  # a monthly charge not seen for this long has stopped (cancelled or lapsed)


class _RecurringRule:
    __slots__ = (
        "counterparty", "usual_day", "amount", "last_date", "months", "extras", "previous", "earlier", "earlier_until"
    )

    def __init__(
        self,
        counterparty: str,
        usual_day: int,
        amount: float,
        last_date: date,
        months: int = 0,
        extras: list[_TxnRow] | None = None,
        previous: float | None = None,
    ) -> None:
        self.counterparty = counterparty
        self.usual_day = usual_day
        self.amount = amount  # positive outflow magnitude of the latest usual charge (a price change shows here)
        self.last_date = last_date
        self.months = months
        self.extras = extras or []  # other charges from the same payee in a month that already had the usual one
        self.previous = previous  # the usual charge before the latest one, when the price changed
        self.earlier: float | None = None  # an older steady amount, when the price stepped earlier in the window
        self.earlier_until: date | None = None

    def stopped(self, today: date) -> bool:
        return (today - self.last_date).days > STOPPED_AFTER_DAYS


def compute_insights(
    conn: sqlite3.Connection,
    forecast: dict[str, Any] | None = None,
    *,
    period: Period = "cycle",
    today: date | None = None,
    paused: bool = False,
) -> MoneyInsights:
    today = today or date.today()
    if paused:
        return MoneyInsights(period=period, as_of=today.isoformat(), paused=True)

    bal_rows = conn.execute("SELECT amount, currency FROM bank_balances").fetchall()
    raw_txns = conn.execute(
        "SELECT booking_date, amount, currency, counterparty, description, category "
        "FROM bank_transactions ORDER BY booking_date ASC, id ASC"
    ).fetchall()

    if not bal_rows and not raw_txns:
        return MoneyInsights(period=period, as_of=today.isoformat(), has_data=False)

    all_txns: list[_TxnRow] = []
    currency_counts: dict[str, int] = defaultdict(int)
    for r in raw_txns:
        try:
            d = date.fromisoformat(str(r[0])[:10])
        except ValueError:
            continue
        if d > today:
            continue
        cur = str(r[2] or "EUR").upper()
        currency_counts[cur] += 1
        who = str(r[3] or r[4] or "Payment").strip() or "Payment"
        cat = str(r[5] or "").strip().lower()
        all_txns.append(_TxnRow(d, float(r[1]), cur, who, cat))

    # One currency per chart: never add forints to euros. The forecast's currency wins, else the one
    # most transactions are in, else the first balance's. Other currencies are listed, not summed.
    if forecast and forecast.get("currency"):
        currency = str(forecast["currency"]).upper()
    elif currency_counts:
        currency = max(currency_counts, key=lambda k: currency_counts[k])
    else:
        currency = str(bal_rows[0][1] or "EUR").upper()
    other_currencies = sorted(
        ({str(r[1] or "EUR").upper() for r in bal_rows} | set(currency_counts)) - {currency}
    )
    txns = [t for t in all_txns if t.currency == currency]
    bal_in_currency = [r for r in bal_rows if str(r[1] or "EUR").upper() == currency]

    if bal_in_currency:
        current_balance = round(sum(float(r[0]) for r in bal_in_currency), 2)
    else:
        current_balance = round(sum(t.amount for t in txns), 2)

    # Balance history uses every row (moves between own accounts cancel out); spending charts skip moves.
    spend = [t for t in txns if t.category not in MOVE_CATEGORIES]
    recurring = _detect_recurring_outflows(spend)
    recurring_names = {r.counterparty for r in recurring}

    payday_date = _resolve_payday(conn, forecast, today)
    cycle_start = _resolve_cycle_start(txns, today)

    runway = _build_runway(
        txns=txns,
        spend=spend,
        recurring=recurring,
        current_balance=current_balance,
        currency=currency,
        payday_date=payday_date,
        forecast=forecast,
        today=today,
    )
    pace = _build_pace(
        txns=spend,
        recurring_names=recurring_names,
        period=period,
        cycle_start=cycle_start,
        payday_date=payday_date,
        today=today,
    )
    breakdown = _build_breakdown(
        txns=spend,
        recurring_names=recurring_names,
        period=period,
        cycle_start=cycle_start,
        today=today,
    )

    return MoneyInsights(
        period=period,
        currency=currency,
        other_currencies=other_currencies,
        as_of=today.isoformat(),
        has_data=bool(txns or bal_rows),
        paused=False,
        runway=runway,
        pace=pace,
        breakdown=breakdown,
    )


def _is_salary(t: _TxnRow) -> bool:
    return t.category == "salary" or (t.amount >= 1000 and "salary" in t.counterparty.lower())


def _is_fixed(t: _TxnRow, recurring_names: set[str]) -> bool:
    return t.category in FIXED_CATEGORIES or t.counterparty in recurring_names


def _resolve_payday(conn: sqlite3.Connection, forecast: dict[str, Any] | None, today: date) -> date | None:
    if forecast and forecast.get("payday"):
        try:
            cand = date.fromisoformat(str(forecast["payday"])[:10])
            if cand >= today:
                return cand
        except ValueError:
            pass
    try:
        return expected_payday(conn, today=today)
    except sqlite3.DatabaseError:
        return None


def _resolve_cycle_start(txns: list[_TxnRow], today: date) -> date:
    salaries = [t.booking_date for t in txns if _is_salary(t) and t.booking_date <= today]
    if salaries and (today - salaries[-1]).days <= 38:
        return salaries[-1]
    return today - timedelta(days=29)


def _detect_recurring_outflows(txns: list[_TxnRow]) -> list[_RecurringRule]:
    """Payees charged about once a month. Each month's usual charge is the one nearest the payee's typical
    amount; any other charge that month is an extra (a one-off top-up or second purchase), not a new price.
    A month with only a different amount is a price change, so the rule's amount is the latest usual charge."""
    by_payee: dict[str, list[_TxnRow]] = defaultdict(list)
    for t in txns:
        if t.amount < 0 and not _is_salary(t):
            by_payee[t.counterparty].append(t)

    rules: list[_RecurringRule] = []
    for payee, items in by_payee.items():
        by_month: dict[tuple[int, int], list[_TxnRow]] = defaultdict(list)
        for t in items:
            by_month[(t.booking_date.year, t.booking_date.month)].append(t)
        if len(by_month) < 2:
            continue
        # Monthly-ish: roughly one charge per month, not 3x/week grocery shops. Small extras to the same payee
        # (a few hundred next to a monthly rent) don't make it a shop: count the charges of the usual size.
        middle = statistics.median(abs(i.amount) for i in items)
        sizable = [t for t in items if abs(t.amount) >= 0.5 * middle]
        if len(sizable) > len(by_month) * 1.4 and items[-1].category not in FIXED_CATEGORIES:
            continue
        singles = [abs(m[0].amount) for m in by_month.values() if len(m) == 1]
        typical = statistics.median(singles or [abs(t.amount) for t in items])
        usual: list[_TxnRow] = []
        extras: list[_TxnRow] = []
        for month in sorted(by_month):
            charges = sorted(by_month[month], key=lambda t: abs(abs(t.amount) - typical))
            usual.append(charges[0])
            extras.extend(charges[1:])
        mags = [abs(t.amount) for t in usual]
        avg_mag = sum(mags) / len(mags)
        spread = max(mags) - min(mags)
        is_fixed_cat = any(t.category in FIXED_CATEGORIES for t in items)
        if not is_fixed_cat:
            # Without a bill or subscription category, it takes three months to call it regular: two different
            # amounts from a shop or a friend are a coincidence, not a price change.
            if len(mags) < 3:
                continue
            steady = spread <= max(5.0, avg_mag * 0.2)
            changed_once = len(set(mags[:-1])) == 1  # a steady price that changed once
            steady_now = max(mags[-3:]) - min(mags[-3:]) <= max(5.0, mags[-1] * 0.02)  # e.g. a switch to a new plan
            if not (steady or changed_once or steady_now):
                continue  # amounts all over the place
        days = sorted(t.booking_date.day for t in usual)
        usual_day = days[len(days) // 2]
        changed = len(mags) >= 2 and abs(mags[-1] - mags[-2]) > 0.005
        rule = _RecurringRule(payee, usual_day, mags[-1], usual[-1].booking_date, len(by_month), sorted(
            extras, key=lambda t: t.booking_date
        ), mags[-2] if changed else None)
        # The amount before the current one, if it differed by more than 20% (a switch of plan, not a rounding).
        older = [t for t in usual if abs(abs(t.amount) - mags[-1]) > mags[-1] * 0.2]
        if older and not changed:
            rule.earlier, rule.earlier_until = abs(older[-1].amount), older[-1].booking_date
        rules.append(rule)
    return sorted(rules, key=lambda r: -r.amount)


def _build_runway(
    *,
    txns: list[_TxnRow],
    spend: list[_TxnRow],
    recurring: list[_RecurringRule],
    current_balance: float,
    currency: str,
    payday_date: date | None,
    forecast: dict[str, Any] | None,
    today: date,
) -> RunwaySeries:
    daily_net: dict[date, float] = defaultdict(float)
    for t in txns:
        daily_net[t.booking_date] += t.amount

    # Walk backwards 13 days from today's booked balance so history[-1] == current_balance.
    history_rev: list[RunwayPoint] = []
    running = current_balance
    for offset in range(14):
        d = today - timedelta(days=offset)
        history_rev.append(RunwayPoint(date=d.isoformat(), balance=round(running, 2), projected=False))
        running -= daily_net.get(d, 0.0)
    history = list(reversed(history_rev))

    days_to_payday = (payday_date - today).days if payday_date else None
    horizon_days = (
        max(1, min(days_to_payday, 35))
        if days_to_payday is not None and days_to_payday > 0
        else (0 if days_to_payday == 0 else 14)
    )
    horizon_end = today + timedelta(days=horizon_days)

    # Upcoming recurring bills between tomorrow and horizon_end (before payday lands).
    bill_cutoff = payday_date - timedelta(days=1) if payday_date and payday_date > today else horizon_end
    upcoming: list[UpcomingBill] = []
    bills_by_date: dict[date, list[UpcomingBill]] = defaultdict(list)
    for rule in recurring:
        if rule.stopped(today):
            continue  # cancelled or lapsed: no bill coming
        for ym in {(today.year, today.month), (horizon_end.year, horizon_end.month)}:
            last_dom = calendar.monthrange(ym[0], ym[1])[1]
            cand = date(ym[0], ym[1], min(rule.usual_day, last_dom))
            if today < cand <= bill_cutoff and (cand - rule.last_date).days >= 20:
                b = UpcomingBill(date=cand.isoformat(), counterparty=rule.counterparty, amount=round(rule.amount, 2))
                upcoming.append(b)
                bills_by_date[cand].append(b)
    upcoming.sort(key=lambda b: (b.date, -b.amount))

    recurring_names = {r.counterparty for r in recurring}
    everyday_cutoff = today - timedelta(days=89)
    everyday_recent = [
        abs(t.amount)
        for t in spend
        if t.amount < 0 and t.booking_date >= everyday_cutoff and not _is_fixed(t, recurring_names)
    ]
    span_days = max(14, (today - min((t.booking_date for t in spend), default=today)).days + 1)
    span_days = min(span_days, 90)
    daily_burn = (sum(everyday_recent) / span_days) if everyday_recent else 0.0

    safe = float(forecast["safe_to_spend"]) if forecast and forecast.get("safe_to_spend") is not None else None
    f_low = float(forecast["low"]) if forecast and forecast.get("low") is not None else None
    f_high = float(forecast["high"]) if forecast and forecast.get("high") is not None else None

    # Anchor projection at today so the dashed line connects seamlessly to history[-1].
    projection: list[RunwayPoint] = []
    if horizon_days > 0:
        projection.append(
            RunwayPoint(
                date=today.isoformat(),
                balance=round(current_balance, 2),
                projected=True,
                low=round(current_balance, 2),
                high=round(current_balance, 2),
                event="Today",
            )
        )
        proj_bal = current_balance
        downside_end = max((safe - f_low) if (safe is not None and f_low is not None) else 0.0, daily_burn * horizon_days * 0.25)
        upside_end = max((f_high - safe) if (safe is not None and f_high is not None) else 0.0, daily_burn * horizon_days * 0.25)

        for step in range(1, horizon_days + 1):
            d = today + timedelta(days=step)
            day_bills = bills_by_date.get(d, [])
            proj_bal -= sum(b.amount for b in day_bills) + daily_burn
            frac = step / horizon_days
            low_val = round(proj_bal - downside_end * frac, 2)
            high_val = round(proj_bal + upside_end * frac, 2)
            event: str | None = None
            if day_bills:
                lead = day_bills[0]
                more = f" +{len(day_bills) - 1}" if len(day_bills) > 1 else ""
                event = f"{lead.counterparty}{more}"
            elif payday_date and d == payday_date:
                event = "Payday"
            projection.append(
                RunwayPoint(
                    date=d.isoformat(),
                    balance=round(proj_bal, 2),
                    projected=True,
                    low=low_val,
                    high=high_val,
                    event=event,
                )
            )

    return RunwaySeries(
        currency=currency,
        current_balance=current_balance,
        safe_to_spend=round(safe, 2) if safe is not None else None,
        low=round(f_low, 2) if f_low is not None else None,
        high=round(f_high, 2) if f_high is not None else None,
        payday=payday_date.isoformat() if payday_date else None,
        days_to_payday=days_to_payday,
        history=history,
        projection=projection,
        upcoming_bills=upcoming,
    )


def _build_pace(
    *,
    txns: list[_TxnRow],
    recurring_names: set[str],
    period: Period,
    cycle_start: date,
    payday_date: date | None,
    today: date,
) -> PaceSeries:
    everyday_by_date: dict[date, float] = defaultdict(float)
    earliest = today
    for t in txns:
        if t.booking_date < earliest:
            earliest = t.booking_date
        if t.amount < 0 and not _is_fixed(t, recurring_names):
            everyday_by_date[t.booking_date] += abs(t.amount)

    if period == "90d":
        # 12 weekly buckets ending today.
        points: list[PacePoint] = []
        totals: list[float] = []
        for idx in range(12):
            w_end = today - timedelta(days=(11 - idx) * 7)
            w_start = w_end - timedelta(days=6)
            if w_end < earliest:
                continue
            wk_sum = round(sum(everyday_by_date.get(w_start + timedelta(days=k), 0.0) for k in range(7)), 2)
            totals.append(wk_sum)
            points.append(
                PacePoint(
                    day=len(points) + 1,
                    date=w_start.isoformat(),
                    label=w_start.strftime("%-d %b"),
                    actual=wk_sum,
                    usual=0.0,
                )
            )
        median_wk = round(statistics.median(totals), 2) if totals else 0.0
        for p in points:
            p.usual = median_wk
        spent_total = round(sum(totals), 2)
        usual_total = round(median_wk * len(points), 2) if points else None
        return PaceSeries(
            bucket_kind="weekly",
            period_label="Last 12 weeks",
            spent_so_far=spent_total,
            usual_at_this_point=usual_total,
            delta=round(spent_total - usual_total, 2) if usual_total is not None else None,
            points=points,
        )

    if period == "30d":
        start = today - timedelta(days=29)
        total_days = 30
        elapsed = 30
        label = "Last 30 days"
    else:
        start = cycle_start
        end = (payday_date - timedelta(days=1)) if (payday_date and payday_date > today) else (start + timedelta(days=29))
        total_days = max(7, min((end - start).days + 1, 35))
        elapsed = min(total_days, max(1, (today - start).days + 1))
        label = f"Since {start.strftime('%-d %b')}"

    # Prior windows of length `total_days` to build the `usual` cumulative curve.
    prior_curves: list[list[float]] = []
    for k in range(1, 4):
        p_end = start - timedelta(days=1 + (k - 1) * total_days)
        p_start = p_end - timedelta(days=total_days - 1)
        if p_end < earliest:
            break
        avail_days = (p_end - max(p_start, earliest)).days + 1
        if avail_days < max(7, total_days // 2):
            break
        scale = total_days / avail_days if avail_days < total_days else 1.0
        cum = 0.0
        curve: list[float] = []
        for d_idx in range(total_days):
            d = p_start + timedelta(days=d_idx)
            cum += everyday_by_date.get(d, 0.0) * scale
            curve.append(cum)
        prior_curves.append(curve)

    points = []
    actual_cum = 0.0
    for d_idx in range(total_days):
        d = start + timedelta(days=d_idx)
        if d_idx < elapsed:
            actual_cum += everyday_by_date.get(d, 0.0)
            act_val: float | None = round(actual_cum, 2)
        else:
            act_val = None
        usual_val = (
            round(sum(c[d_idx] for c in prior_curves) / len(prior_curves), 2)
            if prior_curves
            else round((actual_cum / max(elapsed, 1)) * (d_idx + 1), 2)
        )
        points.append(
            PacePoint(
                day=d_idx + 1,
                date=d.isoformat(),
                label=d.strftime("%-d %b"),
                actual=act_val,
                usual=usual_val,
            )
        )

    spent_so_far = round(actual_cum, 2)
    usual_now = points[elapsed - 1].usual if (points and prior_curves) else None
    delta = round(spent_so_far - usual_now, 2) if usual_now is not None else None
    return PaceSeries(
        bucket_kind="daily_cumulative",
        period_label=label,
        spent_so_far=spent_so_far,
        usual_at_this_point=usual_now,
        delta=delta,
        points=points,
    )


def _classify_category(t: _TxnRow, recurring_names: set[str]) -> tuple[str, str, Literal["fixed", "everyday"]]:
    if t.category in CATEGORY_META:
        return CATEGORY_META[t.category]
    if t.counterparty in recurring_names or t.category in FIXED_CATEGORIES:
        return ("regular_bills", "Regular bills", "fixed")
    if t.category and t.category not in INCOME_CATEGORIES:
        clean = t.category.replace("_", " ").replace("-", " ")
        return (t.category, clean[:1].upper() + clean[1:], "everyday")
    return ("everyday_other", "Everyday", "everyday")


def _build_breakdown(
    *,
    txns: list[_TxnRow],
    recurring_names: set[str],
    period: Period,
    cycle_start: date,
    today: date,
) -> CategoryBreakdown:
    if period == "90d":
        start = today - timedelta(days=89)
        label = "Last 3 months"
    elif period == "30d":
        start = today - timedelta(days=29)
        label = "Last 30 days"
    else:
        start = cycle_start
        label = f"Since {start.strftime('%-d %b')}"

    window_days = max(1, (today - start).days + 1)
    earliest = min((t.booking_date for t in txns), default=today)
    prior_end = start - timedelta(days=1)
    prior_start = max(earliest, prior_end - timedelta(days=89))
    prior_days = (prior_end - prior_start).days + 1 if prior_end >= prior_start else 0

    cat_totals: dict[str, float] = defaultdict(float)
    cat_meta: dict[str, tuple[str, Literal["fixed", "everyday"]]] = {}
    cat_merchants: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    prior_totals: dict[str, float] = defaultdict(float)

    fixed_total = 0.0
    everyday_total = 0.0

    for t in txns:
        if t.amount >= 0 or _is_salary(t):
            continue
        key, title, kind = _classify_category(t, recurring_names)
        mag = abs(t.amount)
        if start <= t.booking_date <= today:
            cat_totals[key] += mag
            cat_meta[key] = (title, kind)
            cat_merchants[key][t.counterparty].append(mag)
            if kind == "fixed":
                fixed_total += mag
            else:
                everyday_total += mag
        elif prior_days >= 14 and prior_start <= t.booking_date <= prior_end:
            prior_totals[key] += mag

    total_spent = round(fixed_total + everyday_total, 2)
    if total_spent <= 0:
        return CategoryBreakdown(period_label=label)

    ordered = sorted(cat_totals.items(), key=lambda kv: -kv[1])
    if len(ordered) > 6:
        top_five = ordered[:5]
        rest_keys = [k for k, _ in ordered[5:]]
        other_amt = sum(cat_totals[k] for k in rest_keys)
        other_prior = sum(prior_totals[k] for k in rest_keys)
        other_merchants: dict[str, list[float]] = defaultdict(list)
        for k in rest_keys:
            for m_name, m_vals in cat_merchants[k].items():
                other_merchants[m_name].extend(m_vals)
        cat_totals["other"] = other_amt
        prior_totals["other"] = other_prior
        cat_meta["other"] = ("Other", "everyday")
        cat_merchants["other"] = other_merchants
        ordered = [*top_five, ("other", other_amt)]

    slices: list[CategorySlice] = []
    for key, amt in ordered:
        title, kind = cat_meta[key]
        usual: float | None = None
        delta: float | None = None
        if prior_days >= 14:
            usual = round(prior_totals.get(key, 0.0) * (window_days / prior_days), 2)
            delta = round(amt - usual, 2)
        merchants = sorted(
            (
                MerchantTotal(name=m_name, amount=round(sum(vals), 2), count=len(vals))
                for m_name, vals in cat_merchants[key].items()
            ),
            key=lambda m: (-m.amount, m.name),
        )[:3]
        slices.append(
            CategorySlice(
                key=key,
                label=title,
                kind=kind,
                amount=round(amt, 2),
                share=round(amt / total_spent, 4),
                usual_amount=usual,
                delta=delta,
                top_merchants=merchants,
            )
        )

    return CategoryBreakdown(
        period_label=label,
        total_spent=total_spent,
        fixed_total=round(fixed_total, 2),
        everyday_total=round(everyday_total, 2),
        categories=slices,
    )


# ---------- data brief for the first look ----------


def _next_on_day(today: date, day: int) -> date:
    """The next date (after today) that falls on this day of the month, clamped to short months."""
    for months_ahead in (0, 1, 2):
        y, m = today.year + (today.month - 1 + months_ahead) // 12, (today.month - 1 + months_ahead) % 12 + 1
        d = date(y, m, min(day, calendar.monthrange(y, m)[1]))
        if d > today:
            return d
    return today + timedelta(days=30)


def data_brief(conn: sqlite3.Connection, today: date | None = None) -> str:
    """A few plain lines the agent starts its first look from: balances, likely recurring charges, regular
    inflows and the likely payday. Heuristics, labelled as such: the agent checks them in its own script."""
    today = today or date.today()
    accounts = conn.execute(
        "SELECT a.name, b.currency, b.amount FROM bank_balances b LEFT JOIN bank_accounts a ON a.id = b.account_id"
    ).fetchall()
    rows = conn.execute(
        "SELECT booking_date, amount, currency, counterparty, category FROM bank_transactions "
        "ORDER BY booking_date ASC, id ASC"
    ).fetchall()
    txns: list[_TxnRow] = []
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        try:
            d = date.fromisoformat(str(r[0])[:10])
        except ValueError:
            continue
        cur = str(r[2] or "EUR").upper()
        counts[cur] += 1
        txns.append(_TxnRow(d, float(r[1]), cur, str(r[3] or "Payment").strip() or "Payment", str(r[4] or "").lower()))
    if not txns and not accounts:
        return "(no bank data yet)"
    currency = max(counts, key=lambda k: counts[k]) if counts else str(accounts[0][1] or "EUR").upper()
    main = [t for t in txns if t.currency == currency]
    lines = [f"Main currency: {currency} ({counts.get(currency, 0)} of {len(txns)} transactions)."]
    if accounts:
        total = sum(float(a[2]) for a in accounts if str(a[1] or "").upper() == currency)
        lines.append(
            "Balances: "
            + "; ".join(f"{a[0] or 'account'} {float(a[2]):.2f} {a[1]}" for a in accounts)
            + f". Total in {currency}: {total:.2f}."
        )

    found = [r for r in _detect_recurring_outflows(main) if not _is_move(r.counterparty, main)]
    recurring = [r for r in found if not r.stopped(today)][:12]
    stopped = [r for r in found if r.stopped(today)][:6]
    if recurring:
        lines.append(
            f"Likely recurring charges in {currency}, still active (counterparty: latest usual amount, usual day, "
            "last seen, months seen):"
        )
        for r in recurring:
            line = f"- {r.counterparty}: {r.amount:.2f}, day {r.usual_day}, {r.last_date}, {r.months} months"
            if r.earlier is not None:
                line += f"; was {r.earlier:.2f} until {r.earlier_until} (a different price or plan before)"
            if r.extras:
                extra = ", ".join(f"{abs(t.amount):.2f} on {t.booking_date}" for t in r.extras[-3:])
                line += f"; plus separate one-off charge(s): {extra} (not a price change)"
            lines.append(line)
        lines.append(f"Sum of these per month: {sum(r.amount for r in recurring):.2f} {currency}.")
    else:
        lines.append("Likely recurring charges: none found by the simple rule.")
    if stopped:
        lines.append(
            f"Stopped (no charge for over {STOPPED_AFTER_DAYS} days, so not a current subscription): "
            + "; ".join(f"{r.counterparty}, last {abs(r.amount):.2f} on {r.last_date}" for r in stopped)
            + "."
        )

    regular = _regular_inflows(main)
    if regular:
        lines.append("Regular inflows (counterparty: typical amount, usual day, months seen):")
        lines += [f"- {who}: {amt:.2f}, day {day}, {n} months" for amt, who, day, n in regular[:3]]
        amt, who, day, _ = regular[0]
        lines.append(f"Likely payday: day {day} ({who}); next {_next_on_day(today, day).isoformat()}.")
    elif any(t.amount > 0 and t.category in MOVE_CATEGORIES for t in main):
        lines.append(
            "Likely payday: none. Money arrives here only as top-ups or moves from the user's own accounts (and "
            "small transfers from people), so this is not where their salary lands: don't name a payday, a salary "
            "or a safe-to-spend amount."
        )
    else:
        lines.append("Likely payday: no regular monthly inflow found.")

    since = today - timedelta(days=30)
    out = [t for t in main if t.amount < 0 and t.booking_date >= since and t.category not in MOVE_CATEGORIES]
    spent = -sum(t.amount for t in out)
    lines.append(f"Money out in the last 30 days (not counting moves between own pots): {spent:.2f} {currency}.")
    return "\n".join(lines)


def first_look_facts(conn: sqlite3.Connection, today: date | None = None) -> dict[str, Any]:
    """What the platform can count from the bank data the moment it lands, for the Connected screen to
    show while Otis works: how much was read, the likely payday and the regular payments. Plain counting,
    the same heuristics as data_brief; what is a subscription is left to Otis."""
    today = today or date.today()
    n_accounts = conn.execute("SELECT count(*) FROM bank_accounts").fetchone()[0]
    rows = conn.execute(
        "SELECT booking_date, amount, currency, counterparty, category FROM bank_transactions "
        "ORDER BY booking_date ASC, id ASC"
    ).fetchall()
    txns: list[_TxnRow] = []
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        try:
            d = date.fromisoformat(str(r[0])[:10])
        except ValueError:
            continue
        cur = str(r[2] or "EUR").upper()
        counts[cur] += 1
        txns.append(_TxnRow(d, float(r[1]), cur, str(r[3] or "Payment").strip() or "Payment", str(r[4] or "").lower()))
    if not txns:
        return {"ready": False, "transactions": 0, "accounts": int(n_accounts)}
    currency = max(counts, key=lambda k: counts[k])
    main = [t for t in txns if t.currency == currency]
    found = [r for r in _detect_recurring_outflows(main) if not _is_move(r.counterparty, main)]
    recurring = [r for r in found if not r.stopped(today)][:8]  # a story card holds 8 lines

    payday: dict[str, Any] | None = None
    if regular := _regular_inflows(main):
        typical, who, day, _ = regular[0]
        payday = {"day": day, "next": _next_on_day(today, day).isoformat(), "from": who, "amount": round(typical, 2)}

    return {
        "ready": True,
        "currency": currency,
        "transactions": len(txns),
        "accounts": int(n_accounts),
        "since": txns[0].booking_date.isoformat(),
        "payday": payday,
        "recurring": [
            {"counterparty": r.counterparty, "amount": round(r.amount, 2), "day": r.usual_day,
             "previous": round(r.previous, 2) if r.previous is not None else None}
            for r in recurring
        ],
        "recurring_total": round(sum(r.amount for r in recurring), 2),
    }


def _regular_inflows(main: list[_TxnRow]) -> list[tuple[float, str, int, int]]:
    """Inflows that could be pay, biggest first: (typical amount, counterparty, usual day, months seen). Top-ups
    and moves between the user's own pots are not pay, and neither is a payee whose money is small next to what
    goes out (friends paying back a share)."""
    out_moves = [t for t in main if t.amount < 0 and t.category not in MOVE_CATEGORIES]
    months_seen = {(t.booking_date.year, t.booking_date.month) for t in main} or {(0, 0)}
    monthly_out = -sum(t.amount for t in out_moves) / len(months_seen)
    inflows: dict[str, list[_TxnRow]] = defaultdict(list)
    for t in main:
        if t.amount > 0 and t.category not in MOVE_CATEGORIES:
            inflows[t.counterparty].append(t)
    regular = []
    for who, items in inflows.items():
        months = {(t.booking_date.year, t.booking_date.month) for t in items}
        typical = statistics.median(abs(t.amount) for t in items)
        if len(months) >= 2 and typical >= 0.25 * monthly_out:
            days = sorted(t.booking_date.day for t in items)
            regular.append((typical, who, days[len(days) // 2], len(months)))
    return sorted(regular, reverse=True)


def _is_move(counterparty: str, txns: list[_TxnRow]) -> bool:
    return all(t.category in MOVE_CATEGORIES for t in txns if t.counterparty == counterparty and t.amount < 0)
