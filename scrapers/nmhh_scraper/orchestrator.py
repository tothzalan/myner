"""Orchestrator coordinating NMHH acquisition, Excel parsing, QA checks, and JSON export."""

from __future__ import annotations

import json
import logging
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .config import NmhhConfig, ProfileTarget, RunMode, generate_profile_targets
from .downloader import (
    AcquisitionResult,
    ExcelAcquisitionClient,
    HttpConditionalDownloader,
    LocalFixtureDownloader,
)
from .models import (
    MarketBenchmarks,
    PhonePackagesDataset,
    ProfileSnapshot,
    TariffRecord,
    TariffSummary,
)
from .parser import parse_nmhh_workbook
from .qa import validate_profile_tariffs

logger = logging.getLogger(__name__)


def compute_market_benchmarks(
    tariffs: list[TariffRecord],
    *,
    voice_bucket: int,
    data_bucket: int,
) -> MarketBenchmarks:
    """Compute overage-safe summary benchmarks (`cheapest_overall`, `cheapest_unthrottled`, etc.)."""
    sorted_tariffs = sorted(tariffs, key=lambda t: (t.avg_monthly_cost_huf, t.rank_in_profile))
    cheapest_overall = _to_summary(sorted_tariffs[0])

    unthrottled = [t for t in sorted_tariffs if t.speed_cap_mbps is None]
    cheapest_unthrottled = _to_summary(unthrottled[0]) if unthrottled else None

    cheapest_per_provider: dict[str, TariffSummary] = {}
    for tariff in sorted_tariffs:
        if tariff.provider not in cheapest_per_provider:
            cheapest_per_provider[tariff.provider] = _to_summary(tariff)

    top5_costs = [t.avg_monthly_cost_huf for t in sorted_tariffs[:5]]
    market_median_top5 = int(round(statistics.median(top5_costs)))

    qualifying = [
        t
        for t in sorted_tariffs
        if (voice_bucket < 1000 or t.is_unlimited_voice)
        and (data_bucket < 999 or t.is_unlimited_data)
    ]
    qual_pool = qualifying if qualifying else sorted_tariffs[:5]
    qualifying_median = int(round(statistics.median(t.avg_monthly_cost_huf for t in qual_pool)))

    return MarketBenchmarks(
        cheapest_overall=cheapest_overall,
        cheapest_unthrottled=cheapest_unthrottled,
        cheapest_per_provider=cheapest_per_provider,
        market_median_top5_huf=market_median_top5,
        qualifying_median_huf=qualifying_median,
    )


def run_nmhh_sync(
    config: NmhhConfig,
    *,
    mode: RunMode = "core_3",
    sms_override: int | None = None,
    snapshot_month: str | None = None,
    force_refresh: bool = False,
    fixtures_dir: Path | None = None,
    json_output_path: Path | None = None,
) -> PhonePackagesDataset:
    """Execute NMHH scrape pipeline: acquire -> parse -> QA -> export data/phone_packages.json."""
    targets = generate_profile_targets(
        config,
        mode=mode,
        snapshot_month=snapshot_month,
        sms_override=sms_override,
    )
    logger.info("Starting NMHH scrape in '%s' mode (%d target profiles)", mode, len(targets))

    client: ExcelAcquisitionClient
    if fixtures_dir is not None:
        client = LocalFixtureDownloader(fixtures_dir)
    else:
        client = HttpConditionalDownloader(
            config.http,
            config.paths.manifest_path,
            force_refresh=force_refresh,
        )

    try:
        acq_results = _acquire_targets(client, targets, max_workers=config.http.max_concurrency)
    finally:
        client.close()

    out_json = json_output_path or config.paths.json_output_path
    snapshots: list[ProfileSnapshot] = []
    missing_urls: list[str] = []

    for acq in acq_results:
        target = acq.target
        if acq.status == "missing_404" or acq.local_path is None or acq.file_sha256 is None:
            missing_urls.append(target.url)
            continue

        tariffs = parse_nmhh_workbook(acq.local_path)
        qa_report = validate_profile_tariffs(
            target.profile_id,
            tariffs,
            expected_providers=config.expected_providers,
        )
        for warning in qa_report.warnings:
            logger.warning("QA warning: %s", warning)

        benchmarks = compute_market_benchmarks(
            tariffs, voice_bucket=target.voice, data_bucket=target.data
        )
        snapshot = ProfileSnapshot(
            profile_id=target.profile_id,
            preset_name=target.preset_name,
            description=target.description,
            voice_minutes=target.voice,
            sms_count=target.sms,
            data_gb=target.data,
            is_unlimited_data_profile=(target.data == 999),
            source_url=target.url,
            local_file=str(acq.local_path),
            file_sha256=acq.file_sha256,
            etag=acq.etag,
            last_modified=acq.last_modified,
            scraped_at_utc=datetime.now(timezone.utc),
            tariff_count=len(tariffs),
            benchmarks=benchmarks,
            tariffs=tariffs,
        )
        snapshots.append(snapshot)
        logger.info(
            "Parsed '%s' (%s): %d tariffs | cheapest=%d Ft (%s %s), unthrottled=%s Ft",
            snapshot.profile_id,
            acq.status,
            snapshot.tariff_count,
            benchmarks.cheapest_overall.avg_monthly_cost_huf,
            benchmarks.cheapest_overall.provider,
            benchmarks.cheapest_overall.plan_name,
            (
                benchmarks.cheapest_unthrottled.avg_monthly_cost_huf
                if benchmarks.cheapest_unthrottled
                else "N/A"
            ),
        )

    if not snapshots:
        raise RuntimeError("Zero NMHH workbooks were parsed; aborting JSON export.")

    dataset = PhonePackagesDataset(
        run_mode=mode,
        generated_at_utc=datetime.now(timezone.utc),
        profile_count=len(snapshots),
        missing_urls=missing_urls,
        total_tariffs=sum(s.tariff_count for s in snapshots),
        profiles=snapshots,
    )
    export_phone_packages_json(dataset, out_json)
    return dataset


def export_phone_packages_json(dataset: PhonePackagesDataset, output_path: Path) -> Path:
    """Atomically write the validated PhonePackagesDataset to UTF-8 JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(f"{output_path.suffix}.tmp")
    serialized = json.dumps(dataset.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(serialized, encoding="utf-8")
    tmp.replace(output_path)
    logger.info(
        "Exported %d NMHH profiles (%d total tariffs, %d bytes) to %s",
        dataset.profile_count,
        dataset.total_tariffs,
        output_path.stat().st_size,
        output_path,
    )
    return output_path


def _acquire_targets(
    client: ExcelAcquisitionClient,
    targets: list[ProfileTarget],
    *,
    max_workers: int,
) -> list[AcquisitionResult]:
    if max_workers <= 1 or len(targets) <= 1:
        return [client.acquire(t) for t in targets]

    with ThreadPoolExecutor(max_workers=min(3, max_workers)) as pool:
        return list(pool.map(client.acquire, targets))


def _to_summary(tariff: TariffRecord) -> TariffSummary:
    return TariffSummary(
        rank_in_profile=tariff.rank_in_profile,
        provider=tariff.provider,
        plan_name=tariff.plan_name,
        avg_monthly_cost_huf=tariff.avg_monthly_cost_huf,
        speed_cap_mbps=tariff.speed_cap_mbps,
        app_only=tariff.app_only,
        caveat_badges=tariff.caveat_badges,
    )
