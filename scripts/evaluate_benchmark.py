"""Evaluate Pipeline Replay against independently reviewed benchmark labels."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from diagnosis import diagnose  # noqa: E402

VALID_CATEGORIES = {
    "application_regression",
    "dependency_installation_failure",
    "dependency_runtime_import_failure",
    "workflow_regression",
    "inconclusive",
}


def compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute coverage, selective risk, accuracy and per-class metrics."""
    if not records:
        raise ValueError("At least one labeled prediction is required.")

    categories = sorted(VALID_CATEGORIES)
    confusion = {gold: {pred: 0 for pred in categories} for gold in categories}
    correct = 0
    covered = 0
    false_positives = 0
    false_negatives = 0

    for row in records:
        gold = row["gold_category"]
        predicted = row["predicted_category"]
        if gold not in VALID_CATEGORIES or predicted not in VALID_CATEGORIES:
            raise ValueError(f"Unknown category in benchmark record: {gold!r}, {predicted!r}")
        confusion[gold][predicted] += 1
        if gold == predicted:
            correct += 1
        if predicted != "inconclusive":
            covered += 1
            if predicted != gold:
                false_positives += 1
        if gold != "inconclusive" and predicted != gold:
            false_negatives += 1

    per_category = {}
    recalls = []
    for category in categories:
        tp = confusion[category][category]
        fp = sum(confusion[other][category] for other in categories if other != category)
        fn = sum(confusion[category][other] for other in categories if other != category)
        support = sum(confusion[category].values())
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall
            else 0.0 if precision == 0 or recall == 0
            else None
        )
        if recall is not None:
            recalls.append(recall)
        per_category[category] = {
            "support": support,
            "true_positive": tp,
            "false_positive": fp,
            "false_negative": fn,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }

    total = len(records)
    selective_correct = sum(
        row["gold_category"] == row["predicted_category"]
        for row in records
        if row["predicted_category"] != "inconclusive"
    )
    return {
        "total_labeled": total,
        "covered": covered,
        "abstentions": total - covered,
        "coverage": covered / total,
        "abstention_rate": (total - covered) / total,
        "overall_accuracy": correct / total,
        "selective_accuracy": selective_correct / covered if covered else None,
        "selective_error_rate": 1 - (selective_correct / covered) if covered else None,
        "false_positive_count": false_positives,
        "false_negative_count": false_negatives,
        "macro_recall_over_present_classes": sum(recalls) / len(recalls) if recalls else None,
        "confusion_matrix": confusion,
        "per_category": per_category,
    }


def _load_labels(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        required = {"image_tag", "gold_category"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("Labels CSV must include image_tag and gold_category columns.")
        labels: dict[str, dict[str, str]] = {}
        for row in reader:
            image_tag = (row.get("image_tag") or "").strip()
            if not image_tag:
                continue
            if image_tag in labels:
                raise ValueError(f"Duplicate annotation for image_tag {image_tag!r}.")
            category = (row.get("gold_category") or "").strip()
            if category not in VALID_CATEGORIES:
                raise ValueError(
                    f"Invalid gold_category for {image_tag!r}: {category!r}. "
                    f"Use one of: {', '.join(sorted(VALID_CATEGORIES))}."
                )
            labels[image_tag] = row
    return labels


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate Pipeline Replay on independently labeled BugSwarm bundles."
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        labels = _load_labels(args.labels)
        items = manifest.get("items")
        if not isinstance(items, list):
            raise ValueError("Manifest must contain an items list.")

        metadata = {
            item["image_tag"]: item
            for item in items
            if isinstance(item, dict) and isinstance(item.get("image_tag"), str)
        }
        unknown = sorted(set(labels) - set(metadata))
        if unknown:
            raise ValueError(f"Labels contain image_tags not present in the manifest: {unknown[:5]}")

        records = []
        for image_tag, label in sorted(labels.items()):
            item = metadata[image_tag]
            bundle_path = (args.manifest.parent / item["bundle_path"]).resolve()
            bundle_root = args.manifest.parent.resolve()
            if bundle_root not in bundle_path.parents:
                raise ValueError(f"Bundle path escapes benchmark output directory: {item['bundle_path']}")
            bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
            result = diagnose(bundle)
            predicted = result.get("category", "inconclusive")
            records.append({
                "image_tag": image_tag,
                "repository": item.get("repository"),
                "gold_category": label["gold_category"],
                "predicted_category": predicted,
                "confidence": result.get("confidence"),
                "diagnosis_status": result.get("status"),
                "correct": predicted == label["gold_category"],
                "abstained": predicted == "inconclusive",
            })

        metrics = compute_metrics(records)
        report = {
            "dataset": manifest.get("dataset"),
            "dataset_version": manifest.get("dataset_version"),
            "benchmark_scope": (
                "GitHub Actions only; active, reproducible Python fail-pass pairs whose "
                "BugSwarm passed build exactly matches the collector's selected baseline."
            ),
            "label_source": "Independent human annotations in the supplied labels CSV; BugSwarm patch classifications are not treated as root-cause labels.",
            "metrics": metrics,
            "predictions": records,
        }
        output = args.output or (args.manifest.parent / "evaluation-report.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        predictions_path = output.with_name("predictions.csv")
        with predictions_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(records[0].keys()))
            writer.writeheader()
            writer.writerows(records)

        print(f"Labeled cases evaluated: {metrics['total_labeled']}")
        print(f"Coverage: {metrics['coverage']:.1%}")
        print(f"Abstention rate: {metrics['abstention_rate']:.1%}")
        print(f"Overall accuracy: {metrics['overall_accuracy']:.1%}")
        selective = metrics["selective_accuracy"]
        print(f"Selective accuracy: {selective:.1%}" if selective is not None else "Selective accuracy: n/a (no covered cases)")
        print(f"False positives: {metrics['false_positive_count']}")
        print(f"Report: {output}")
        print(f"Predictions: {predictions_path}")
        return 0
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        print(f"Benchmark evaluation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
