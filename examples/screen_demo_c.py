"""Run Demo C screening on the 30-case dataset and save a ranked report."""

from __future__ import annotations

import argparse
from pathlib import Path

from ep_mcp.models.screening import Label, ScreeningResult
from ep_mcp.services.screening import (
    FixtureScreeningRepository,
    ScreeningInputError,
    ScreeningService,
)


def _table(result: ScreeningResult) -> str:
    lines = [
        "| rank | candidate | label | tier | score | comp | P_chance | key evidence | action |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    chance = {
        dossier.candidate.candidate_id: (
            "-"
            if dossier.crossmatch.p_chance is None
            else f"{dossier.crossmatch.p_chance:.3f}"
        )
        for dossier in result.dossiers
    }
    for row in result.report.rows:
        lines.append(
            "| {rank} | {cid} | {label} | {tier} | {score} | {comp} | {pc} | {ev} | {action} |".format(
                rank=row.rank,
                cid=row.candidate_id,
                label=row.label,
                tier=row.tier,
                score="-" if row.score is None else f"{row.score:.1f}",
                comp="-" if row.completeness is None else f"{row.completeness:.2f}",
                pc=chance.get(row.candidate_id, "-"),
                ev="; ".join(row.key_evidence) or "-",
                action=row.recommended_action,
            )
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        required=True,
        help="Path for the full ScreeningResult JSON (ranking + dossiers).",
    )
    parser.add_argument(
        "--dossiers",
        type=Path,
        help="Optional path for a JSON list containing only the returned dossiers.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        help="Optional Demo C dataset JSON; defaults to the bundled synthetic fixture.",
    )
    parser.add_argument(
        "--candidate-id",
        action="append",
        dest="candidate_ids",
        help="Restrict to one or more candidate IDs (repeatable).",
    )
    parser.add_argument(
        "--label",
        action="append",
        dest="labels",
        choices=(
            "XRB-like",
            "CV-like",
            "ambiguous-type",
            "insufficient",
            "known-XRB",
            "known-CV",
            "excluded-AGN",
            "excluded-flare",
        ),
        help="Keep only these labels (repeatable).",
    )
    parser.add_argument(
        "--min-score", type=float, help="Keep candidates with winning score >= value."
    )
    parser.add_argument("--limit", type=int, help="Keep at most N ranked rows.")
    args = parser.parse_args()

    repository = (
        FixtureScreeningRepository.from_path(args.dataset)
        if args.dataset
        else FixtureScreeningRepository.bundled()
    )
    service = ScreeningService(repository)
    try:
        labels = [Label(label) for label in args.labels] if args.labels else None
        result = service.screen(
            candidate_ids=args.candidate_ids,
            labels=labels,
            minimum_score=args.min_score,
            limit=args.limit,
        )
    except ScreeningInputError as exc:
        parser.error(str(exc))

    print(_table(result))
    print()
    print("label counts:", result.report.label_counts)
    for warning in result.report.warnings:
        print("warning:", warning)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"saved {args.output}")
    if args.dossiers:
        args.dossiers.parent.mkdir(parents=True, exist_ok=True)
        payload = (
            "[\n"
            + ",\n".join(
                dossier.model_dump_json(indent=2) for dossier in result.dossiers
            )
            + "\n]\n"
        )
        args.dossiers.write_text(payload, encoding="utf-8")
        print(f"saved {args.dossiers}")


if __name__ == "__main__":
    main()
