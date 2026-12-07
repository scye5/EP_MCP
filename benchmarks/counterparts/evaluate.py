"""Replay frozen catalogue inputs and score against the independent manifest."""

import argparse
import asyncio
import hashlib
import json
from collections.abc import Iterable
from itertools import groupby
from pathlib import Path

from ep_mcp.models import Epoch, Localization, Provenance, ProviderOutcome, Record
from ep_mcp.models.archive import (
    ArchiveQueryResult,
    Cone,
    Counterpart,
    ProviderCapabilities,
    archive_request_id,
)
from benchmarks.compare import cones_equivalent, geometry_delta
from ep_mcp.services.association import (
    AssociationResult,
    BackgroundDensity,
    associate,
    association_region,
)
from ep_mcp.services.metadata import MetadataResolver

from .astrometry import audit_astrometry, published_gaia_check
from .cases import DIRECTORY, POLICY, STAMP, Case, load_manifest, observation

Query = ArchiveQueryResult[Counterpart]
SNAPSHOT = DIRECTORY / "catalogue-snapshot.json"


class CatalogueSnapshot(Record):
    region: Cone
    providers: list[Query]


class Snapshot(Record):
    dataset_id: str
    version: str
    cases: dict[str, CatalogueSnapshot]


class ReplayCatalogue:
    def __init__(self, region: Cone, query: Query):
        self.region = region
        self.query = query

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider=self.query.outcome.provider, operations=("cone_search",)
        )

    async def cone_search(self, region: Cone) -> Query:
        # 冻结几何与当前计算结果可能在最后几位浮点上不同（libm / BLAS / 平台的
        # 差异），因此按 1 微角秒级容差比较，而不是逐位相等。
        if not cones_equivalent(region, self.region):
            delta = geometry_delta(region, self.region)
            raise ValueError(
                "replay geometry differs from frozen archive request beyond "
                f"tolerance: {delta}"
            )
        return self.query.model_copy(deep=True)


def synthetic_source(
    provider: str, name: str, offset: float, aliases: tuple[str, ...] = ()
) -> Counterpart:
    gaia = provider == "Gaia"
    return Counterpart(
        name=name,
        aliases=aliases,
        localization=Localization(
            ra_deg=(offset / 3600) % 360,
            dec_deg=0,
            reference_epoch=Epoch(value="2016.0", format="jyear", scale="TCB")
            if gaia
            else None,
            original={},
        ),
        original={"ref_epoch": 2016.0} if gaia else {},
        provenance=[
            Provenance(
                evidence_id=f"synthetic-m62/{provider}/{name}",
                provider=provider,
                release="synthetic-m62",
                record_id=name,
                retrieved_at=STAMP,
                field_locator=name,
                extraction_method="constructed control",
            )
        ],
    )


def synthetic_inputs(case: Case, region: Cone) -> CatalogueSnapshot:
    target = synthetic_source("SIMBAD", "HD SYNTHETIC-TARGET", 15)
    foreground = synthetic_source("SIMBAD", "SYNTHETIC foreground", 2)
    rows = {
        "crowd": [
            target,
            foreground,
            synthetic_source("NED", "SYNTHETIC background", -155),
            synthetic_source("NED", "SYNTHETIC NED identity", 15, (target.name or "",)),
            synthetic_source(
                "Gaia", "SYNTHETIC Gaia identity", 15, (target.name or "",)
            ),
        ],
        "tie": [
            synthetic_source("SIMBAD", "SYNTHETIC east", 8),
            synthetic_source("NED", "SYNTHETIC west", -8),
        ],
        "empty": [],
        "interloper": [foreground],
        "provider_loss": [target],
    }[case.scenario or ""]
    queries = []
    for provider in ("SIMBAD", "NED", "Gaia"):
        items = [item for item in rows if item.provenance[0].provider == provider]
        partial = case.scenario == "provider_loss" and provider == "SIMBAD"
        unavailable = case.scenario == "provider_loss" and provider == "NED"
        outcome = ProviderOutcome(
            provider=provider,
            release="synthetic-m62",
            operation="cone_search",
            query=region.model_dump(mode="json"),
            status="partial"
            if partial
            else "unavailable"
            if unavailable
            else "ok"
            if items
            else "empty",
        )
        queries.append(
            Query(
                request_id=archive_request_id(outcome),
                outcome=outcome,
                items=items,
                truncated=partial,
                warnings=("Synthetic provider loss",) if unavailable else (),
            )
        )
    return CatalogueSnapshot(region=region, providers=queries)


async def run_case(
    case: Case, resolver: MetadataResolver, frozen: CatalogueSnapshot | None = None
) -> AssociationResult:
    target, search = observation(case, resolver)
    region = association_region(target, search)
    if frozen is None:
        if case.origin != "synthetic":
            raise ValueError(f"missing catalogue input for {case.id}")
        frozen = synthetic_inputs(case, region)
    providers = {
        query.outcome.provider: ReplayCatalogue(frozen.region, query)
        for query in frozen.providers
    }
    if len(frozen.providers) != 3 or set(providers) != {"SIMBAD", "NED", "Gaia"}:
        raise ValueError(f"invalid provider list for {case.id}")
    return await associate(
        target,
        search=search,
        simbad=providers["SIMBAD"],
        ned=providers["NED"],
        gaia=providers["Gaia"],
        background=BackgroundDensity(
            sources_per_arcsec2=0.001,
            population_and_estimation="Constructed homogeneous background",
        )
        if case.scenario == "crowd"
        else None,
    )


class CaseResult(Record):
    case_id: str
    origin: str
    scope: str
    stratum: str
    state: str
    association_status: str
    localization: dict[str, object]
    providers: list[dict[str, object]]
    alternatives: list[dict[str, object]]
    reference_matches: list[dict[str, object]]
    found_truth: bool | None
    lowest_truth_rank: int | None
    highest_truth_rank: int | None
    labelled_tp: int
    labelled_fp: int
    labelled_fn: int
    adjudicable_negatives: int
    unadjudicated_groups: int
    astrometry: dict[str, float | int | None]


def canonical(names: Iterable[str]) -> set[str]:
    return {" ".join(name.split()).casefold() for name in names if name.strip()}


def evaluate_case(case: Case, result: AssociationResult) -> CaseResult:
    names = [
        canonical(
            name
            for r in group.measurements
            for name in (r.source.name or "", *r.source.aliases)
        )
        for group in result.alternatives
    ]
    scores = [a.measurements[0].log_density_per_arcsec2 for a in result.alternatives]
    matches = []
    labelled: set[int] = set()
    tp = fp = fn = negatives = 0
    lowest = highest = None
    for ref in case.references:
        occurrences = [
            i for i, aliases in enumerate(names) if aliases & canonical(ref.aliases)
        ]
        matches.append(
            {
                "reference_id": ref.id,
                "status": ref.status,
                "alias_adjudicable": bool(ref.aliases),
                "returned_group_positions": [i + 1 for i in occurrences],
            }
        )
        if ref.status == "rejected" and ref.aliases:
            negatives += 1
            fp += bool(occurrences)
            labelled.update(occurrences)
        if ref.status != "confirmed":
            continue
        tp += bool(occurrences)
        fn += not occurrences
        labelled.update(occurrences)
        for i in occurrences:
            score = scores[i]
            if score is not None:
                # Numerical equality for log densities is distinct from scientific ambiguity.
                ties = [
                    j + 1
                    for j, x in enumerate(scores)
                    if x is not None and abs(x - score) <= 1e-12
                ]
                lowest, highest = min(ties), max(ties)
                break
    return CaseResult(
        case_id=case.id,
        origin=case.origin,
        scope=case.scope,
        stratum=case.stratum,
        state=case.state,
        association_status=result.status,
        localization={
            "search_radius_arcsec": result.region.radius if result.region else None,
            "reported_radius_arcsec": result.observation.localization.reported_radius_arcsec,
            "analysis_confidence": result.observation.metadata.get(
                "pos_err_containment_probability"
            ),
            "published_confidence_at_reported_radius": case.published_confidence,
            "ep_sigma_arcsec": result.ep_sigma_arcsec,
        },
        providers=[
            {
                "provider": q.outcome.provider,
                "status": q.outcome.status,
                "detail": q.outcome.detail,
                "complete": q.query_complete,
                "truncated": q.truncated,
                "returned": len(q.items),
                "warnings": q.warnings,
            }
            for q in result.queries
        ],
        alternatives=[
            {
                "identifiers": a.identifiers,
                "measurements": [
                    {
                        "provider": m.source.provenance[0].provider,
                        "record_id": m.source.provenance[0].record_id,
                        "name": m.source.name,
                    }
                    for m in a.measurements
                ],
                "separation_arcsec": a.measurements[0].separation_arcsec,
                "score_basis": a.measurements[0].score_basis,
                "log_density": scores[i],
                "likelihood_ratio": a.measurements[0].likelihood_ratio,
            }
            for i, a in enumerate(result.alternatives)
        ],
        reference_matches=matches,
        found_truth=bool(tp) if case.state == "resolved" else None,
        lowest_truth_rank=lowest,
        highest_truth_rank=highest,
        labelled_tp=tp,
        labelled_fp=fp,
        labelled_fn=fn,
        adjudicable_negatives=negatives,
        unadjudicated_groups=len(result.alternatives) - len(labelled),
        astrometry=audit_astrometry(result),
    )


def fraction(numerator: int, denominator: int) -> dict[str, int | float | None]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
    }


def summarize(cases: list[CaseResult], cutoffs: list[int]) -> dict[str, object]:
    positive = [case for case in cases if case.found_truth is not None]
    negative = [case for case in cases if case.state == "negative"]
    tp = sum(case.labelled_tp for case in cases)
    fp = sum(case.labelled_fp for case in cases)
    fn = sum(case.labelled_fn for case in cases)
    labelled_negatives = sum(case.adjudicable_negatives for case in cases)
    plausible = [
        r
        for case in cases
        for r in case.reference_matches
        if r["status"] == "plausible"
    ]
    matchable = [r for r in plausible if r["alias_adjudicable"]]
    return {
        "case_count": len(cases),
        "complete_case_count": sum(
            case.association_status != "incomplete_search" for case in cases
        ),
        "retrieval_recall": fraction(tp, tp + fn),
        "top_k_recall": {
            str(k): {
                "pessimistic": fraction(
                    sum(
                        c.highest_truth_rank is not None and c.highest_truth_rank <= k
                        for c in positive
                    ),
                    len(positive),
                ),
                "optimistic": fraction(
                    sum(
                        c.lowest_truth_rank is not None and c.lowest_truth_rank <= k
                        for c in positive
                    ),
                    len(positive),
                ),
            }
            for k in cutoffs
        },
        "labelled_pair_counts": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "labelled_negatives": labelled_negatives,
        },
        "labelled_pair_precision": fraction(tp, tp + fp)
        if labelled_negatives
        else None,
        "labelled_pair_f1": fraction(2 * tp, 2 * tp + fp + fn)
        if labelled_negatives
        else None,
        "labelled_rejected_proposal_fraction": fraction(fp, tp + fp)
        if labelled_negatives
        else None,
        "negative_control_any_proposal": fraction(
            sum(bool(c.alternatives) for c in negative), len(negative)
        ),
        "unadjudicated_groups": sum(c.unadjudicated_groups for c in cases),
        "plausible_references_with_crosswalk": fraction(len(matchable), len(plausible)),
        "plausible_reference_retrieval": fraction(
            sum(bool(r["returned_group_positions"]) for r in matchable), len(matchable)
        ),
        "false_unique_association_rate": fraction(0, 0),
        "confidence_calibration": {
            "eligible_count": 0,
            "value": None,
            "reason": "Uncalibrated position ranks lack association probabilities and the cohort lacks an applicable containment sample.",
        },
    }


async def evaluate(snapshot_file: Path = SNAPSHOT) -> dict[str, object]:
    manifest = load_manifest()
    snapshot = Snapshot.model_validate_json(snapshot_file.read_bytes())
    if (snapshot.dataset_id, snapshot.version) != (
        manifest.dataset_id,
        manifest.version,
    ):
        raise ValueError("snapshot and manifest refer to different benchmark releases")
    if set(snapshot.cases) != {
        case.id for case in manifest.cases if case.origin == "observed"
    }:
        raise ValueError("frozen observed case set differs from the manifest")
    resolver = MetadataResolver(POLICY)
    cases = []
    gaia_audit = None
    for case in manifest.cases:
        result = await run_case(case, resolver, snapshot.cases.get(case.id))
        cases.append(evaluate_case(case, result))
        if case.id == "ep241109a":
            gaia_audit = published_gaia_check(result)

    def stratum(case: CaseResult) -> tuple[str, str, str]:
        return case.origin, case.scope, case.stratum

    return {
        "dataset_id": manifest.dataset_id,
        "version": manifest.version,
        "review_status": manifest.review_status,
        "methodology": "M3.0-v1",
        "manifest_sha256": hashlib.sha256(
            (DIRECTORY / "manifest.yaml").read_bytes()
        ).hexdigest(),
        "snapshot_sha256": hashlib.sha256(snapshot_file.read_bytes()).hexdigest(),
        "policy_sha256": hashlib.sha256(POLICY.read_bytes()).hexdigest(),
        "published_gaia_audit": gaia_audit,
        "strata": {
            "/".join(key): summarize(list(members), manifest.top_k)
            for key, members in groupby(sorted(cases, key=stratum), stratum)
        },
        "synthetic_controls_summary": summarize(
            [c for c in cases if c.origin == "synthetic"], manifest.top_k
        ),
        "cases": [case.model_dump(mode="json") for case in cases],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = (
        json.dumps(
            asyncio.run(evaluate(args.snapshot)),
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
        + "\n"
    )
    if args.output:
        args.output.write_text(result)
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
