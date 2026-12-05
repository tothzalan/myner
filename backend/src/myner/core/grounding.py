"""The number check: every amount in a chat reply must be backed by something from the run.

Before a chat reply reaches the user, each material number in it (an amount, a percentage, anything with
a unit or over 1,000) is looked up in the evidence: this run's tool results, the context the agent started
with (minus its own earlier replies), and the user's own words. A number passes when it equals an evidence
number to the precision it is written in ("1.35M" covers 1,347,138), or is one simple scaling of one (a
monthly figure ×12, a four-month total ÷4). Numbers stated as conditions or guesses ("if the car costs
about 3M", "(my guess)") pass: saying an assumption out loud is the honest way to use one.

What it can't do: prove a number is the right one. A figure a script printed passes even if the script
used a made-up constant, so the prompt's rules on numbers still matter. Pair sums and ratios are not
accepted as derivations: with hundreds of transaction amounts in the evidence, almost any number would be
the sum of two of them. Derived figures should be computed with a tool, which the prompt asks for anyway.
"""

from __future__ import annotations

import bisect
import json
import re
from dataclasses import dataclass, field

MULTIPLIERS = {
    "k": 1e3,
    "ezer": 1e3,
    "e": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "million": 1e6,
    "millió": 1e6,
    "bn": 1e9,
    "billion": 1e9,
    "milliárd": 1e9,
    "mrd": 1e9,
}
CURRENCY = r"(?:Ft|HUF|EUR|USD|GBP|CHF|€|\$|£|forint)"

# A number as people write it: 31,900 · 31 900 · 4.500 · 1.35 · 2,5 · 5388552.0
NUMBER = r"\d{1,3}(?:[ ,.\u00a0\u202f]\d{3})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)?"
SUFFIX = r"(?:\s?(?P<mult>k|K|ezer|e|M|m|mn|million|millió|bn|billion|milliárd|mrd)\b)?"
UNIT = rf"(?:\s?(?P<unit>%|{CURRENCY}))?"
TOKEN = re.compile(
    # A currency written right before the number ("Ft3,990", "€12") stands in for the space before it.
    # "4.09/month" is a number; "12/05" is not.
    rf"(?:(?<!\w)(?P<cur>{CURRENCY})\s?|(?<![\w./:]))(?P<num>{NUMBER}){SUFFIX}{UNIT}(?![\w:]|/\d)",
)
RANGE_DASH = re.compile(r"^\s?(?:[–-]|to|and|és|-tól)\s?$")

# A clause that states an assumption: its numbers are allowed without evidence.
ASSUMING = re.compile(
    r"\b(if|assuming|assume|suppose|say it|let's say|for example|e\.g\.|my guess|guess|estimate|estimated|"
    r"hypothetical|ha|feltéve|tegyük fel|becslés|becsült|például)\b",
    re.IGNORECASE,
)
CLAUSE_BREAK = re.compile(r"[;:!?\n]|[.,](?=\s|$)|\s[—–-]\s")
HEDGE = re.compile(
    r"\b(about|around|roughly|nearly|almost|approximately|approx|over|under|some|kb\.?|körülbelül|"
    r"nagyjából|mintegy)\s*$",
    re.IGNORECASE,
)
MONTHS = (
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|január|február|március|április|május|június|július|"
    r"augusztus|szeptember|október|november|december)\b"
)
DATEISH = re.compile(rf"^\s?{MONTHS}|{MONTHS}\.?\s?$", re.IGNORECASE)

SCALES = (12,)  # a month and a year; other scalings (a four-month total / 4) should be computed by a tool


@dataclass
class Figure:
    text: str
    value: float
    unit: float  # the last significant place it is written to ("1.35M" -> 10,000)
    hedged: bool = False
    percent: bool = False
    hi: float | None = None  # "2 to 2.5M": value is the low end, hi the high end


@dataclass
class Verdict:
    checked: list[str] = field(default_factory=list)
    unbacked: list[str] = field(default_factory=list)
    assumed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.unbacked

    def as_dict(self) -> dict[str, list[str]]:
        return {"checked": self.checked, "unbacked": self.unbacked, "assumed": self.assumed}


def _parse(num: str) -> tuple[float, float]:
    """(value, place of the last written digit). Groups of exactly three digits after a separator are
    thousands; anything else after a separator is a decimal part."""
    groups = re.split(r"[ ,.\u00a0\u202f]", num)
    if len(groups) > 1 and all(len(g) == 3 for g in groups[1:]) and len(groups[0]) <= 3:
        digits, decimals = "".join(groups), ""
    elif len(groups) > 2 and all(len(g) == 3 for g in groups[1:-1]):
        digits, decimals = "".join(groups[:-1]), groups[-1]
    elif len(groups) == 2:
        digits, decimals = groups
    else:
        digits, decimals = "".join(groups), ""
    value = float(f"{digits}.{decimals}" if decimals else digits)
    place = 10.0 ** -len(decimals) if decimals.strip("0") else 1.0
    if not decimals:  # 50,000 is written to the ten thousand; 31,900 to the hundred
        stripped = digits.rstrip("0")
        place = 10.0 ** (len(digits) - len(stripped)) if stripped else 1.0
    return value, place


def figures(text: str, *, material_only: bool = True) -> list[Figure]:
    """The numbers in a text. material_only skips counts, days, years and times: what's left is money,
    percentages and anything large."""
    out: list[Figure] = []
    matches = list(TOKEN.finditer(text))
    skip: set[int] = set()
    for i, m in enumerate(matches):
        if i in skip:
            continue
        try:
            value, place = _parse(m.group("num"))
        except ValueError:
            continue
        mult_word = (m.group("mult") or "").lower()
        mult = MULTIPLIERS.get(mult_word, 1.0)
        unit = m.group("unit") or ""
        has_currency = bool(m.group("cur")) or (unit not in ("", "%"))
        # "2 to 2.5M", "30–50,000 Ft": one figure from low to high; the low end takes the high end's size.
        hi = None
        if i + 1 < len(matches) and RANGE_DASH.match(text[m.end() : matches[i + 1].start()]):
            nxt = matches[i + 1]
            nmult = MULTIPLIERS.get((nxt.group("mult") or "").lower(), 1.0)
            nval, _ = _parse(nxt.group("num"))
            if not mult_word:
                if nmult > 1:
                    mult = nmult
                elif nval >= 1000 and value < 1000 and nxt.group("num").endswith("000"):
                    mult = 1000.0
            hi = nval * nmult
            has_currency = has_currency or bool(nxt.group("unit") or nxt.group("cur"))
            unit = unit or nxt.group("unit") or ""
            skip.add(i + 1)
        value *= mult
        place *= mult
        percent = unit == "%"
        if material_only:
            before, after = text[max(0, m.start() - 12) : m.start()], text[m.end() : m.end() + 12]
            plain = not (has_currency or percent or mult > 1)
            if plain and value < 1000:
                continue
            if plain and float(value).is_integer() and 1900 <= value <= 2100:
                continue  # a year
            if DATEISH.search(before) or DATEISH.match(after):
                continue
        hedged = bool(HEDGE.search(text[max(0, m.start() - 20) : m.start()]))
        end = matches[i + 1].end() if hi is not None else m.end()
        out.append(
            Figure(
                text=text[m.start() : end].strip(),
                value=abs(value),
                unit=place,
                hedged=hedged,
                percent=percent,
                hi=abs(hi) if hi is not None else None,
            )
        )
    return out


def evidence_numbers(*texts: str) -> list[float]:
    """Every number in the evidence, read both as people write them and digit run by digit run (JSON and
    SQL output), so "[1,234]" counts as 1234 and as 1 and 234."""
    found: set[float] = set()
    for text in texts:
        if not text:
            continue
        for f in figures(text, material_only=False):
            found.add(round(f.value, 6))
        for raw in re.findall(r"\d+(?:\.\d+)?", text):
            found.add(round(float(raw), 6))
    return sorted(v for v in found if v >= 0)  # 0 too: "a 0 Ft package" is a fact a tool can return


def _tolerance(f: Figure) -> float:
    """Half the last written place ("1.35M" is 1,345,000 to 1,355,000), at least 0.5%; "about" allows 5%.
    Never more than 10%: "2M" must not stand for 2.4M."""
    tol = max(f.unit / 2, f.value * 0.005)
    if f.hedged:
        tol = max(tol, f.value * 0.05)
    return min(tol, f.value * 0.10)


def _near(values: list[float], target: float, tol: float) -> bool:
    i = bisect.bisect_left(values, target - tol)
    return i < len(values) and values[i] <= target + tol


def backed(f: Figure, evidence: list[float]) -> bool:
    tol = _tolerance(f)
    if f.hi is not None:  # a range is backed when something it claims to cover is in it
        lo, hi = sorted((f.value, f.hi))
        return _near(evidence, (lo + hi) / 2, (hi - lo) / 2 + tol)
    if _near(evidence, f.value, tol):
        return True
    if f.percent:
        return False  # a percentage must be computed by a tool, not inferred
    tol = min(max(f.unit / 2, f.value * 0.005), f.value * 0.10)  # a scaled match gets no "about" leeway
    for n in SCALES:
        if _near(evidence, f.value * n, tol * n) or _near(evidence, f.value / n, tol / n):
            return True
    return False


SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def clauses(text: str) -> list[tuple[str, bool]]:
    """(clause, is_question). A number in a question is a proposal to the user, not a claim."""
    out = []
    for sentence in SENTENCE.split(text):
        question = sentence.rstrip().endswith("?")
        out += [(c, question) for c in CLAUSE_BREAK.split(sentence) if c and c.strip()]
    return out


def check(reply: str, evidence: list[float]) -> Verdict:
    v = Verdict()
    for clause, question in clauses(reply.replace("**", "").replace("__", "")):
        assuming = question or bool(ASSUMING.search(clause))
        for f in figures(clause):
            v.checked.append(f.text)
            if backed(f, evidence):
                continue
            if assuming:
                v.assumed.append(f.text)
            else:
                v.unbacked.append(f.text)
    return v


def strip_own_replies(context: str) -> str:
    """The agent's own earlier words are not evidence: a number it made up last time must not back the
    same number this time. Drops the assistant lines of Recent chat and the Recent runs block."""
    out, skipping = [], False
    for line in context.splitlines():
        if line.startswith("## "):
            skipping = line.startswith("## Recent runs")
        if skipping or line.startswith("assistant:"):
            continue
        out.append(line)
    return "\n".join(out)


def retry_message(v: Verdict) -> str:
    listed = ", ".join(dict.fromkeys(v.unbacked))
    return (
        f"Check your numbers before you send this. These aren't in any tool result from this run or in the "
        f"user's words: {listed}. Compute each one with a tool (shell), or, if it depends on something you "
        f'can\'t see, say it as a condition or a guess ("if the car costs about 3M Ft, ...") or ask the user. '
        f"Then write the reply again."
    )


# ---------- comparison findings: a saving a market tool found must reach the reply ----------

COMPARISON_TOOLS = ("find_cheapest_eu_subscription_country", "compare_bank_account_fees", "compare_mobile_tariffs")


@dataclass
class Finding:
    tool: str
    names: list[str]  # any one of these in the reply counts as saying it
    say: str  # the finding in one line, for the note that sends the reply back
    amounts: list[float] = field(default_factory=list)  # the saving a month and a year: one must be said too


def comparison_findings(named_outputs: list[tuple[str, str]]) -> list[Finding]:
    """The savings this run's comparison tools found (one per tool: its latest call that found one)."""
    found: dict[str, Finding] = {}
    for tool, raw in named_outputs:
        if tool not in COMPARISON_TOOLS:
            continue
        try:
            d = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(d, dict):
            continue
        f = _finding(tool, d)
        if f:
            found[tool] = f
    return list(found.values())


def _finding(tool: str, d: dict) -> Finding | None:
    if tool == "find_cheapest_eu_subscription_country":
        saving, country = d.get("estimated_monthly_savings_huf") or 0, d.get("best_country")
        if saving <= 0 or not country:
            return None
        what = ", ".join(d.get("matched_subscriptions") or []) or "these subscriptions"
        yearly = d.get("estimated_annual_savings_huf") or saving * 12
        usd = [v for v in (d.get("monthly_savings_usd"), d.get("annual_savings_usd")) if v]
        say = f"{what} cost about {saving:,} HUF a month less in {country}"
        return Finding(tool, [country], say, [saving, yearly, *usd])
    if tool == "compare_bank_account_fees":
        saving = d.get("estimated_monthly_savings_huf") or 0
        if not d.get("is_overpaying") or saving <= 0:
            return None
        options = d.get("top_alternatives") or [d.get("cheapest_package") or {}]
        names = [n for o in options for n in (o.get("package_name"), str(o.get("bank_name") or "").split(" ")[0]) if n]
        best = d.get("cheapest_package") or {}
        return Finding(
            tool,
            names,
            f"{best.get('package_name')} ({best.get('bank_name')}) is about {saving:,} HUF a month cheaper than "
            "what they pay now",
            [saving, d.get("estimated_annual_savings_huf") or saving * 12],
        )
    if tool == "compare_mobile_tariffs":
        saving = d.get("monthly_savings_vs_cheapest_huf") or 0
        best = d.get("cheapest_overall") or {}
        if not d.get("is_overpaying") or saving <= 0 or not best:
            return None
        names = [n for n in (best.get("provider"), best.get("plan_name")) if n]
        plan = f"{best.get('provider')} {best.get('plan_name')}"
        return Finding(tool, names, f"{plan} saves about {saving:,} HUF a month", [saving, saving * 12])
    return None


def unsaid(reply: str, findings: list[Finding]) -> list[Finding]:
    """Findings the reply leaves out: it must name where the saving is and say how much (a month or a year,
    to the precision it is written in, "about" allowing 5%). Naming the country but quoting its price was
    not enough for the user to see the saving."""
    low = reply.casefold()
    said = figures(reply, material_only=False)

    def says_amount(f: Finding) -> bool:
        return not f.amounts or any(abs(x.value - a) <= max(a * 0.05, x.unit / 2) for x in said for a in f.amounts)

    return [f for f in findings if not (any(n.casefold() in low for n in f.names) and says_amount(f))]


def findings_message(missing: list[Finding]) -> str:
    lines = "; ".join(f.say for f in missing)
    return (
        f"Your comparison found a saving that your reply leaves out: {lines}. Say it in one or two sentences, "
        "naming where it is and how much, with its catch (a cheaper country's price only applies if the user "
        "is billed there; a cheaper bank package has conditions and means switching). Then write the reply again."
    )
