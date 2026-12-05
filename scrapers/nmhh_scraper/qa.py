"""QA & Drift-Detection checks for parsed NMHH tariff sheets."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import TariffRecord


class QaValidationError(ValueError):
    """Raised when a parsed NMHH workbook fails mandatory QA & schema checks."""


@dataclass
class QaReport:
    profile_id: str
    tariff_count: int
    providers_present: list[str]
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.errors


def validate_profile_tariffs(
    profile_id: str,
    tariffs: list[TariffRecord],
    *,
    expected_providers: list[str] | tuple[str, ...] = ("One", "Yettel", "Telekom"),
    min_rows: int = 3,
) -> QaReport:
    """Verify row count, non-zero prices, provider coverage, and price ordering."""
    providers_seen = sorted({t.provider for t in tariffs})
    report = QaReport(
        profile_id=profile_id,
        tariff_count=len(tariffs),
        providers_present=providers_seen,
    )

    if len(tariffs) < min_rows:
        report.errors.append(
            f"Expected at least {min_rows} tariffs in '{profile_id}', got {len(tariffs)}"
        )

    non_positive = [t.plan_name for t in tariffs if t.avg_monthly_cost_huf <= 0]
    if non_positive:
        report.errors.append(
            f"Non-positive monthly prices found in '{profile_id}': {non_positive}"
        )

    lower_seen = {p.lower() for p in providers_seen}
    missing_providers = [p for p in expected_providers if p.lower() not in lower_seen]
    if missing_providers:
        report.errors.append(
            f"Missing expected telecom providers in '{profile_id}': {missing_providers}"
        )

    for prev, curr in zip(tariffs, tariffs[1:]):
        if curr.avg_monthly_cost_huf < prev.avg_monthly_cost_huf:
            report.warnings.append(
                f"Tariffs not monotonically sorted by cost in '{profile_id}' "
                f"({prev.avg_monthly_cost_huf} Ft -> {curr.avg_monthly_cost_huf} Ft)"
            )
            break

    if not report.passed:
        raise QaValidationError("; ".join(report.errors))

    return report
