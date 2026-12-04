from __future__ import annotations

"""Development-only bootstrap training pipeline.

The training entrypoint deliberately performs a metadata-only scan of the full
feature matrix to predeclare chronological partitions. It then materializes only
rows strictly before the lockbox boundary. Lockbox labels/features are loaded by
the evaluation path only.
"""

import base64
import hashlib
import importlib.metadata
import json
import math
import os
import pickle
import platform
import sys
from concurrent.futures import Executor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from . import artifact, calibration, models, structural, volatility
from .features import (
    CAUSAL_INTERACTION_FEATURE_NAMES, CAUSAL_INTERACTION_POLICY,
    CAUSAL_INTERACTION_SOURCE_NAMES,
    derive_causal_interactions as derive_causal_interactions_from_feature_map,
)
from .config import BootstrapSettings
from .leakage import audit_dataset_rows
from .metrics import ProbabilityMetrics, probability_metrics
from .provenance import verify_artifact
from .splits import MarketIndex, WalkForwardSplit, make_walk_forward_splits
from .types import FeatureRow


MODEL_VERSION = "bootstrap-hybrid-v5"
FEATURE_SCHEMA_VERSION = 5
STRUCTURAL_SIMULATIONS = 512
MIN_HISTORICAL_EVALUATION_SECONDS = 60.0
KALSHI_FLOW_PREFIXES = (
    "kalshi_trade_volume_",
    "kalshi_yes_taker_imbalance_",
    "kalshi_trade_return_",
)
STRUCTURAL_FEATURES = (
    "btc_close",
    "strike",
    "seconds_remaining",
    "btc_realized_vol_60s",
    "btc_return_5s",
    "btc_return_5s_available",
)
PRIOR_FEATURES = (
    "kalshi_mid",
    "kalshi_quote_available",
    "kalshi_last_trade_yes",
    "kalshi_trade_available",
)


class TrainingError(RuntimeError):
    """Raised when a leakage-safe experiment cannot be trained."""


@dataclass(frozen=True)
class PartitionPlan:
    development_groups: tuple[str, ...]
    calibration_groups: tuple[str, ...]
    lockbox_groups: tuple[str, ...]
    boundaries: artifact.SplitBoundaries


@dataclass(frozen=True)
class DatasetContext:
    dataset_path: Path
    manifest_path: Path
    provenance_path: Path
    feature_names: tuple[str, ...]
    input_hashes: dict[str, str]
    plan: PartitionPlan
    mistakes_only: bool = False
    selected_tickers: tuple[str, ...] = ()
    selected_labels: tuple[tuple[str, int], ...] = ()


def _structural_scores(
    model: structural.StructuralModel,
    rows: Sequence[FeatureRow],
    *,
    executor: Executor | None = None,
    progress: Callable[[int, int], None] | None = None,
    gpu_backend: object | None = None,
) -> list[float]:
    """The same seeded Monte Carlo rows, on verified GPU or bounded CPU workers."""
    states = tuple(structural.structural_state_from_row(row) for row in rows)
    return structural.predict_probabilities(
        model, states, executor=executor, progress=progress,
        gpu_backend=gpu_backend,
    )


def _calibration_structural_scores(
    model: structural.StructuralModel,
    rows: Sequence[FeatureRow],
    *,
    progress: Callable[[int, int], None] | None = None,
) -> list[float]:
    """Use GPU only after proven CPU parity and a representative speed check.

    The rest of calibration (labels, model, holdout partitions, and fitting
    mathematics) remains unchanged. CUDA failure in auto mode replays the
    entire batch on CPU through structural.predict_probabilities.
    """
    from . import cuda_training
    from concurrent.futures import ProcessPoolExecutor
    from contextlib import nullcontext
    import multiprocessing

    sample = tuple(
        structural.structural_state_from_row(row) for row in rows[:24]
    )
    gpu_backend = cuda_training.choose_structural_gpu_backend(model, sample)
    workers = 0 if gpu_backend is not None else _structural_worker_count()
    pool = (
        ProcessPoolExecutor(
            max_workers=workers,
            mp_context=multiprocessing.get_context("spawn"),
        ) if workers > 1 else nullcontext(None)
    )
    with pool as executor:
        return _structural_scores(
            model, rows, executor=executor, progress=progress,
            gpu_backend=gpu_backend,
        )


@dataclass(frozen=True)
class FittedBootstrapPipeline:
    """Serializable fitted pipeline consumed by Task 8 evaluation and Task 9 live inference."""

    outcome_feature_names: tuple[str, ...]
    required_feature_names: tuple[str, ...]
    outcome_model_name: str
    outcome_model: object
    logistic_model: object
    structural_model: structural.StructuralModel
    residual_model: models.ResidualModel
    stacker: models.Stacker
    calibrator: calibration.Calibrator
    # Existing hash-sealed V5 pickles predate this optional field. getattr
    # below keeps every previously promoted bundle loadable without re-fitting.
    volatility_overlay: volatility.VolatilityOverlay | None = None

    def base_candidate(
        self, rows: Sequence[FeatureRow], *,
        structural_executor: Executor | None = None,
        structural_progress: Callable[[int, int], None] | None = None,
        structural_gpu_backend: object | None = None,
    ) -> list[float]:
        """Return candidate probability without computing zero-weight components.

        This matches predict()['candidate'] exactly, but avoids unnecessary
        Monte Carlo when the existing model assigned structural weight zero.
        Used solely for pre-lockbox volatility candidate selection.
        """
        selected = tuple(rows)
        if not selected or any(not is_evaluation_row(r) for r in selected):
            raise TrainingError("base candidate requires causally evaluable historical rows")
        _require_feature_schema(selected, self.required_feature_names)
        x = _matrix(selected, self.outcome_feature_names)
        weights = self.stacker.weights
        active: dict[str, list[float]] = {}
        prior = [_kalshi_prior(row) for row in selected]
        if weights.get("kalshi_prior", 0.0) > 0:
            active["kalshi_prior"] = prior
        if weights.get("historical_ml", 0.0) > 0:
            active["historical_ml"] = _predict_classifier(self.outcome_model, x)
        if weights.get("structural", 0.0) > 0:
            active["structural"] = _structural_scores(
                self.structural_model, selected,
                executor=structural_executor, progress=structural_progress,
                gpu_backend=structural_gpu_backend,
            )
        if weights.get("residual_corrected", 0.0) > 0:
            active["residual_corrected"] = self.residual_model.predict(x, prior)
        if not active:
            raise TrainingError("incumbent has no active prediction components")
        raw = self.calibrator.predict(self.stacker.predict(active))
        existing_overlay = getattr(self, "volatility_overlay", None)
        if existing_overlay is None:
            return [float(p) for p in raw]
        return [existing_overlay.predict(p, row.features) for p, row in zip(raw, selected)]

    def predict(
        self, rows: Sequence[FeatureRow], *,
        structural_executor: Executor | None = None,
        structural_progress: Callable[[int, int], None] | None = None,
        structural_gpu_backend: object | None = None,
    ) -> dict[str, list[float]]:
        selected = tuple(rows)
        if not selected:
            raise TrainingError("prediction requires at least one row")
        _require_feature_schema(selected, self.required_feature_names)
        if any(not is_evaluation_row(row) for row in selected):
            raise TrainingError("historical pipeline prediction requires a causally evaluable checkpoint")

        x = _matrix(selected, self.outcome_feature_names)
        prior = [_kalshi_prior(row) for row in selected]
        historical = _predict_classifier(self.outcome_model, x)
        logistic = _predict_classifier(self.logistic_model, x)
        structural_p = _structural_scores(
            self.structural_model, selected,
            executor=structural_executor, progress=structural_progress,
            gpu_backend=structural_gpu_backend,
        )
        residual_p = self.residual_model.predict(x, prior)
        component_map = {
            "kalshi_prior": prior,
            "historical_ml": historical,
            "structural": structural_p,
            "residual_corrected": residual_p,
        }
        active = {
            name: values
            for name, values in component_map.items()
            if self.stacker.weights.get(name, 0.0) > 0.0
        }
        raw = self.stacker.predict(active)
        base = self.calibrator.predict(raw)
        overlay = getattr(self, "volatility_overlay", None)
        candidate = base if overlay is None else [
            overlay.predict(p, row.features) for p, row in zip(base, selected)
        ]
        outputs = {
            "candidate": candidate,
            "kalshi_prior": prior,
            "structural": structural_p,
            "logistic": logistic,
            "naive_50": [0.5] * len(selected),
            "historical_ml": historical,
            "residual_corrected": residual_p,
        }
        if overlay is not None:
            outputs["volatility_analytic"] = [
                (estimate.probability_above if (
                    estimate := volatility.analytic_estimate(row.features)
                ) is not None else p)
                for row, p in zip(selected, base)
            ]
        return outputs


def is_evaluation_row(row: FeatureRow) -> bool:
    seconds = row.features.get("seconds_remaining")
    if seconds is None or not math.isfinite(seconds):
        return False
    return seconds >= MIN_HISTORICAL_EVALUATION_SECONDS


def _dataset_paths(root: Path) -> tuple[Path, Path, Path]:
    root = root.resolve()
    return (
        root / "derived" / "features.parquet",
        root / "manifests" / "dataset" / "features.parquet.manifest.json",
        root / "derived" / "features.provenance.json",
    )


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TrainingError(f"cannot read verified training metadata: {path}") from exc
    if not isinstance(value, dict):
        raise TrainingError(f"training metadata must be a JSON object: {path}")
    return value


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _verified_dataset_metadata(root: Path) -> tuple[Path, Path, Path, tuple[str, ...], dict[str, str]]:
    """Verify the dataset independently of production promotion eligibility."""
    dataset_path, manifest_path, provenance_path = _dataset_paths(root)
    try:
        verified = verify_artifact(dataset_path, manifest_path)
    except Exception as exc:  # provenance module exposes domain-specific integrity errors
        raise TrainingError("feature dataset failed manifest verification") from exc
    if not verified:
        raise TrainingError("feature dataset failed manifest verification")

    manifest = _read_json(manifest_path)
    metadata_value = manifest.get("metadata")
    if not isinstance(metadata_value, dict):
        raise TrainingError("dataset manifest lacks metadata")
    metadata = dict(metadata_value)
    if metadata.get("schema_version") != FEATURE_SCHEMA_VERSION:
        raise TrainingError("obsolete feature dataset schema; rebuild the dataset before training")
    feature_names = tuple(str(value) for value in metadata.get("feature_names", ()))
    if not feature_names:
        raise TrainingError("dataset manifest lacks exact feature-name order")
    manifest_sha = str(manifest.get("sha256", "")).lower()
    if len(manifest_sha) != 64 or any(character not in "0123456789abcdef" for character in manifest_sha):
        raise TrainingError("dataset manifest lacks a valid SHA-256")

    provenance = _read_json(provenance_path)
    if str(provenance.get("dataset_sha256", "")).lower() != manifest_sha:
        raise TrainingError("dataset provenance hash does not match verified parquet")
    inputs = provenance.get("inputs")
    if not isinstance(inputs, list):
        raise TrainingError("dataset provenance lacks input hash list")
    input_hashes: dict[str, str] = {"derived/features.parquet": manifest_sha}
    for item in inputs:
        if not isinstance(item, dict) or "path" not in item or "sha256" not in item:
            raise TrainingError("dataset provenance contains malformed input hash")
        input_hashes[str(item["path"])] = str(item["sha256"]).lower()
    input_hashes["derived/features.provenance.json"] = _sha256_file(provenance_path)
    input_hashes["manifests/dataset/features.parquet.manifest.json"] = _sha256_file(manifest_path)

    from .protected_holdout import assert_training_dataset_clean
    assert_training_dataset_clean(root, dataset_path)
    return dataset_path, manifest_path, provenance_path, feature_names, input_hashes


def _verified_context(root: Path, *, mistakes_only: bool = False, correct_only: bool = False) -> DatasetContext:
    dataset_path, manifest_path, provenance_path, feature_names, input_hashes = _verified_dataset_metadata(root)

    if mistakes_only and correct_only:
        raise TrainingError("training cannot use mistake and refresher datasets simultaneously")
    previous_lockbox_end = _previous_lockbox_end_ts_ns(root)
    selected_tickers: tuple[str, ...] = ()
    selected_labels: tuple[tuple[str, int], ...] = ()
    if mistakes_only or correct_only:
        mode = "correct" if correct_only else "mistake"
        # Selection uses source-verified final records from development only.
        # Neither the calibration nor the reserved lockbox case is inspected.
        plan, selected_cases = _learning_partition_plan(root, dataset_path, previous_lockbox_end, mode=mode)
        selected_tickers = plan.development_groups
        selected_labels = tuple(
            (case.market_ticker, 1 if case.selected_label == "yes" else 0)
            for case, _path, _digest in selected_cases
        )
        for _case, path, digest in selected_cases:
            input_hashes[path.relative_to(root).as_posix()] = digest
    else:
        plan = _partition_plan(dataset_path, previous_lockbox_end_ts_ns=previous_lockbox_end)
    return DatasetContext(
        dataset_path=dataset_path,
        manifest_path=manifest_path,
        provenance_path=provenance_path,
        feature_names=feature_names,
        input_hashes=input_hashes,
        plan=plan,
        mistakes_only=mistakes_only or correct_only,
        selected_tickers=selected_tickers,
        selected_labels=selected_labels,
    )


def _metadata_groups(dataset_path: Path) -> list[tuple[str, int, int]]:
    import pyarrow.parquet as pq

    table = pq.read_table(
        dataset_path,
        columns=["market_ticker", "split_group_id", "checkpoint_ts_ns"],
    )
    data = table.to_pydict()
    groups: dict[str, tuple[int, int]] = {}
    for ticker, group_id, ts in zip(data["market_ticker"], data["split_group_id"], data["checkpoint_ts_ns"]):
        group = str(group_id or ticker)
        timestamp = int(ts)
        if group not in groups:
            groups[group] = (timestamp, timestamp)
        else:
            low, high = groups[group]
            groups[group] = (min(low, timestamp), max(high, timestamp))
    ordered = sorted(((group, low, high) for group, (low, high) in groups.items()), key=lambda item: item[1])
    if len(ordered) < 12:
        raise TrainingError("at least 12 chronological markets are required for train/calibration/lockbox separation")
    if any(current[1] <= previous[1] for previous, current in zip(ordered, ordered[1:])):
        raise TrainingError("market groups are not strictly chronological")
    return ordered


def _previous_lockbox_end_ts_ns(root: Path) -> int | None:
    """Return the latest previously consumed lockbox endpoint, failing closed on bad reports."""
    report_dir = root.resolve() / "reports"
    if not report_dir.exists():
        return None

    endpoints: list[int] = []
    for path in sorted(report_dir.glob("evaluation-*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TrainingError(f"cannot establish an untouched lockbox: unreadable report {path.name}") from exc
        if not isinstance(payload, dict):
            raise TrainingError(f"cannot establish an untouched lockbox: malformed report {path.name}")
        report = payload.get("report", payload)
        if not isinstance(report, dict):
            raise TrainingError(f"cannot establish an untouched lockbox: malformed report {path.name}")
        try:
            start_ns = int(report["lockbox_start_ts_ns"])
            end_ns = int(report["lockbox_end_ts_ns"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TrainingError(f"cannot establish an untouched lockbox: missing interval in {path.name}") from exc
        if start_ns <= 0 or end_ns < start_ns:
            raise TrainingError(f"cannot establish an untouched lockbox: invalid interval in {path.name}")
        endpoints.append(end_ns)

    return max(endpoints) if endpoints else None


def _partition_plan(
    dataset_path: Path,
    *,
    previous_lockbox_end_ts_ns: int | None = None,
) -> PartitionPlan:
    """Build chronological splits, reserving only genuinely new groups after any used lockbox."""
    ordered = _metadata_groups(dataset_path)

    if previous_lockbox_end_ts_ns is None:
        count = len(ordered)
        lockbox_count = max(2, count // 10)
        calibration_count = max(2, count // 10)
        development_count = count - lockbox_count - calibration_count
        if development_count < 8:
            raise TrainingError("insufficient development markets after reserving calibration and lockbox")
        development = ordered[:development_count]
        calibration_groups = ordered[development_count : development_count + calibration_count]
        lockbox = ordered[development_count + calibration_count :]
    else:
        # A previous evaluation consumes its full interval. Old groups may enter
        # development/calibration, but only whole market groups strictly after
        # the latest consumed endpoint may form the next lockbox.
        historical = [item for item in ordered if item[2] <= previous_lockbox_end_ts_ns]
        lockbox = [item for item in ordered if item[1] > previous_lockbox_end_ts_ns]
        if len(lockbox) < 2:
            raise TrainingError("insufficient genuinely new markets after the previously evaluated lockbox")
        calibration_count = max(2, len(historical) // 10)
        development_count = len(historical) - calibration_count
        if development_count < 8:
            raise TrainingError("insufficient historical development markets before the new lockbox")
        development = historical[:development_count]
        calibration_groups = historical[development_count:]

    boundaries = artifact.SplitBoundaries(
        train_start_ts_ns=min(item[1] for item in development),
        train_end_ts_ns=max(item[2] for item in development),
        calibration_start_ts_ns=min(item[1] for item in calibration_groups),
        calibration_end_ts_ns=max(item[2] for item in calibration_groups),
        lockbox_start_ts_ns=min(item[1] for item in lockbox),
        lockbox_end_ts_ns=max(item[2] for item in lockbox),
    )
    return PartitionPlan(
        development_groups=tuple(item[0] for item in development),
        calibration_groups=tuple(item[0] for item in calibration_groups),
        lockbox_groups=tuple(item[0] for item in lockbox),
        boundaries=boundaries,
    )


def _mistake_partition_plan(
    root: Path,
    dataset_path: Path,
    previous_lockbox_end_ts_ns: int | None,
) -> tuple[PartitionPlan, tuple]:
    """Backward-compatible mistake-only selection entry point."""
    return _learning_partition_plan(root, dataset_path, previous_lockbox_end_ts_ns, mode="mistake")


def _correct_partition_plan(
    root: Path,
    dataset_path: Path,
    previous_lockbox_end_ts_ns: int | None,
) -> tuple[PartitionPlan, tuple]:
    """Correct-and-confident refresher selection entry point."""
    return _learning_partition_plan(root, dataset_path, previous_lockbox_end_ts_ns, mode="correct")


def _learning_windows(
    dataset_path: Path, previous_lockbox_end_ts_ns: int | None,
) -> tuple[list[tuple[str, int, int]], list[tuple[str, int, int]], list[tuple[str, int, int]], int]:
    """Choose development/calibration/lockbox from chronology without labels."""

    if previous_lockbox_end_ts_ns is None:
        raise TrainingError("learning cycles require a previously evaluated baseline")
    all_groups = _metadata_groups(dataset_path)
    fresh = [group for group in all_groups if group[1] > previous_lockbox_end_ts_ns]
    if len(fresh) < 20:
        raise TrainingError("at least 20 genuinely new markets are required after the previously evaluated lockbox")
    lockbox_count = max(2, len(fresh) // 5)
    new_lockbox = fresh[-lockbox_count:]
    pre_lockbox = fresh[:-lockbox_count]
    calibration_count = max(2, len(pre_lockbox) // 10)
    calibration_groups = pre_lockbox[-calibration_count:]
    calibration_start_ns = calibration_groups[0][1]
    development_candidates = [group for group in all_groups if group[2] < calibration_start_ns]
    return development_candidates, calibration_groups, new_lockbox, len(fresh)


def _learning_partition_plan(
    root: Path,
    dataset_path: Path,
    previous_lockbox_end_ts_ns: int | None,
    *, mode: str,
) -> tuple[PartitionPlan, tuple]:
    """Select only eligible development cases; keep later calibration population-representative."""

    if mode not in ("mistake", "correct"):
        raise TrainingError("unsupported training-cycle mode")

    if previous_lockbox_end_ts_ns is None:
        raise TrainingError("learning cycles require prior evaluation and promoted baseline")
    if not (root / "models" / "default.json").is_file():
        raise TrainingError("learning cycles require an existing promoted default model")

    development_candidates, calibration_groups, new_lockbox, _fresh_count = _learning_windows(
        dataset_path, previous_lockbox_end_ts_ns,
    )

    # Protect holdouts BEFORE reading a single mistake-pool case.
    allowed = {group[0] for group in development_candidates}
    from .mistake_learning import verified_mistake_pool, MistakePoolError
    from .correct_learning import verified_correct_pool
    try:
        if mode == "mistake":
            cases = verified_mistake_pool(root, allowed_tickers=allowed)
        else:
            cases = verified_correct_pool(root, allowed_tickers=allowed)
    except MistakePoolError as exc:
        raise TrainingError("a selected learning-case source failed integrity verification") from exc

    by_ticker = {case.market_ticker: (case, path, digest) for case, path, digest in cases}
    development = [group for group in development_candidates if group[0] in by_ticker]
    if len(development) < 12:
        raise TrainingError(
            f"{mode} training has {len(development)} eligible causal market groups in the "
            "development window; at least 12 are required. "
            "Only eligible settled cases with rebuilt causal historical features qualify. "
            "Calibration remains representative and the new evaluation lockbox untouched."
        )

    # Training uses only selected mistake/low-confidence market groups.
    if max(g[2] for g in development) >= min(g[1] for g in calibration_groups):
        raise TrainingError("selected mistake market overlaps the unbiased calibration period")
    if max(g[2] for g in calibration_groups) >= min(g[1] for g in new_lockbox):
        raise TrainingError("calibration market overlaps new untouched lockbox")

    plan = PartitionPlan(
        development_groups=tuple(g[0] for g in development),
        calibration_groups=tuple(g[0] for g in calibration_groups),
        lockbox_groups=tuple(g[0] for g in new_lockbox),
        boundaries=artifact.SplitBoundaries(
            train_start_ts_ns=min(g[1] for g in development),
            train_end_ts_ns=max(g[2] for g in development),
            calibration_start_ts_ns=min(g[1] for g in calibration_groups),
            calibration_end_ts_ns=max(g[2] for g in calibration_groups),
            lockbox_start_ts_ns=min(g[1] for g in new_lockbox),
            lockbox_end_ts_ns=max(g[2] for g in new_lockbox),
        ),
    )
    selected = tuple(by_ticker[group] for group in plan.development_groups)
    return plan, selected


def _table_to_rows(table, feature_names: Sequence[str]) -> tuple[FeatureRow, ...]:
    data = table.to_pydict()
    source_columns = [name for name in table.column_names if name.startswith("source_ts__")]
    rows: list[FeatureRow] = []
    for index in range(table.num_rows):
        features: dict[str, float] = {}
        for name in feature_names:
            value = data[name][index]
            features[name] = float(value) if value is not None and math.isfinite(float(value)) else 0.0
        sources = {
            name.removeprefix("source_ts__"): int(data[name][index])
            for name in source_columns
            if data[name][index] is not None
        }
        # Derive identical causal features from existing hash-verified Parquet
        # columns. No new unlabeled history, hidden future candle or BRTI is
        # reconstructed, and no raw data/lockbox input is rewritten.
        features.update(derive_causal_interactions_from_feature_map(features))
        rows.append(
            FeatureRow(
                market_ticker=str(data["market_ticker"][index]),
                market_date=None if data["market_date"][index] is None else str(data["market_date"][index]),
                split_group_id=None if data["split_group_id"][index] is None else str(data["split_group_id"][index]),
                checkpoint_ts_ns=int(data["checkpoint_ts_ns"][index]),
                label_yes=int(data["label_yes"][index]),
                features=features,
                source_max_ts_ns=sources,
            )
        )
    return tuple(rows)


def _read_rows_before_lockbox(context: DatasetContext) -> tuple[FeatureRow, ...]:
    import pyarrow.parquet as pq

    columns = [
        "market_ticker",
        "market_date",
        "split_group_id",
        "checkpoint_ts_ns",
        "label_yes",
        *context.feature_names,
    ]
    schema = pq.read_schema(context.dataset_path)
    columns.extend(name for name in schema.names if name.startswith("source_ts__"))
    filters = [("checkpoint_ts_ns", "<", context.plan.boundaries.lockbox_start_ts_ns)]
    if context.mistakes_only:
        # Only selected development rows and independent later calibration rows
        # may be materialized; never other market labels or held-out lockbox rows.
        allowed = (*context.selected_tickers, *context.plan.calibration_groups)
        filters.append(("market_ticker", "in", list(allowed)))
    table = pq.read_table(
        context.dataset_path,
        columns=columns,
        filters=filters,
    )
    rows = _table_to_rows(table, context.feature_names)
    if any(row.checkpoint_ts_ns >= context.plan.boundaries.lockbox_start_ts_ns for row in rows):
        raise TrainingError("training loader materialized a lockbox row")
    return rows


def load_lockbox_rows(
    root: Path, boundaries: artifact.SplitBoundaries, *,
    experiment: artifact.ModelBundle | None = None,
) -> tuple[FeatureRow, ...]:
    """Materialize the predeclared untouched lockbox; never selected error-only rows."""
    context = _verified_context(root)
    learning_inputs = {} if experiment is None else {
        path: sha for path, sha in experiment.input_hashes.items()
        if path.startswith(("mistake_pool/", "correct_pool/"))
    }
    if not learning_inputs:
        if context.plan.boundaries != boundaries:
            raise TrainingError("current dataset partition boundaries do not match experiment bundle")
    else:
        # In mistake-only training, the development partition is intentionally
        # sparse, so its chronology differs from the standard full-data plan.
        # Validate frozen experiment inputs without looking at lockbox outcomes.
        expected_dataset_hash = experiment.input_hashes.get("derived/features.parquet")
        if not expected_dataset_hash or expected_dataset_hash != context.input_hashes["derived/features.parquet"]:
            raise TrainingError("mistake experiment dataset hash has changed since training")
        if boundaries.lockbox_start_ts_ns <= _previous_lockbox_end_ts_ns(root):
            raise TrainingError("mistake experiment lockbox overlaps an already evaluated interval")
        kind = "correct" if any(p.startswith("correct_pool/") for p in learning_inputs) else "mistake"
        if any(p.startswith("mistake_pool/") for p in learning_inputs) and kind == "correct":
            raise TrainingError("training bundle cannot mix mistake and correct fit examples")
        expected_root = (root.resolve() / ("correct_pool" if kind == "correct" else "mistake_pool")).resolve()
        for relative, expected in learning_inputs.items():
            path = (root.resolve() / relative).resolve()
            if expected_root not in path.parents:
                raise TrainingError("learning case path escapes its immutable pool")
            if not path.is_file() or _sha256_file(path) != expected:
                raise TrainingError("pinned training case changed since model fitting")
        from .mistake_learning import MistakePoolError, verified_mistake_pool
        from .correct_learning import verified_correct_pool
        selected = {Path(relative).stem for relative in learning_inputs}
        try:
            verified_cases = (
                verified_correct_pool(root, allowed_tickers=selected)
                if kind == "correct" else verified_mistake_pool(root, allowed_tickers=selected)
            )
        except MistakePoolError as exc:
            raise TrainingError("learning case source provenance failed before evaluation") from exc
        if {case.market_ticker for case, _, _ in verified_cases} != selected:
            raise TrainingError("pinned learning-case source missing")
        # Whole-market group boundaries must remain intact and locked.
        groups = _metadata_groups(context.dataset_path)
        locked = [g for g in groups if boundaries.lockbox_start_ts_ns <= g[1] <= boundaries.lockbox_end_ts_ns]
        if len(locked) < 2 or min(g[1] for g in locked) != boundaries.lockbox_start_ts_ns:
            raise TrainingError("predeclared mistake-only lockbox markets no longer match dataset")
        if max(g[2] for g in locked) != boundaries.lockbox_end_ts_ns:
            raise TrainingError("mistake-only lockbox final market boundary mismatch")
        if any(g[2] > boundaries.lockbox_end_ts_ns for g in locked):
            raise TrainingError("mistake-only lockbox group extends beyond its reserved boundary")
    import pyarrow.parquet as pq

    columns = [
        "market_ticker",
        "market_date",
        "split_group_id",
        "checkpoint_ts_ns",
        "label_yes",
        *context.feature_names,
    ]
    schema = pq.read_schema(context.dataset_path)
    columns.extend(name for name in schema.names if name.startswith("source_ts__"))
    table = pq.read_table(
        context.dataset_path,
        columns=columns,
        filters=[
            ("checkpoint_ts_ns", ">=", boundaries.lockbox_start_ts_ns),
            ("checkpoint_ts_ns", "<=", boundaries.lockbox_end_ts_ns),
        ],
    )
    return _table_to_rows(table, context.feature_names)


def _group(row: FeatureRow) -> str:
    return row.split_group_id or row.market_ticker


def _rows_for_groups(rows: Sequence[FeatureRow], groups: Sequence[str]) -> tuple[FeatureRow, ...]:
    wanted = set(groups)
    return tuple(row for row in rows if _group(row) in wanted)


def _development_splits(rows: Sequence[FeatureRow], groups: Sequence[str]) -> list[WalkForwardSplit]:
    first_ts: dict[str, int] = {}
    for row in rows:
        group = _group(row)
        first_ts[group] = min(first_ts.get(group, row.checkpoint_ts_ns), row.checkpoint_ts_ns)
    markets = tuple(
        MarketIndex(market_ticker=group, split_group_id=group, first_checkpoint_ts_ns=first_ts[group])
        for group in groups
    )
    count = len(markets)
    validation_markets = max(1, count // 6)
    min_train = max(4, count // 2)
    return make_walk_forward_splits(
        markets,
        min_train_markets=min_train,
        validation_markets=validation_markets,
        embargo_markets=1,
    )


def _filtered_rows(rows: Sequence[FeatureRow], *, remove_btc: bool = False, remove_kalshi_flow: bool = False) -> tuple[FeatureRow, ...]:
    output: list[FeatureRow] = []
    for row in rows:
        features = {
            name: value
            for name, value in row.features.items()
            if not (remove_btc and name.startswith("btc_"))
            and not (remove_kalshi_flow and name.startswith(KALSHI_FLOW_PREFIXES))
        }
        output.append(row.model_copy(update={"features": features}))
    return tuple(output)


def _later_metrics(result: models.CandidateResults, rows: Sequence[FeatureRow], candidate: str | None = None) -> ProbabilityMetrics:
    name = candidate or result.best_candidate
    predictions = result.oof_predictions[name]
    positions = models._oof_scoring_positions(rows, predictions)
    if not positions:
        raise TrainingError("candidate produced no development OOF predictions")
    positions.sort(key=lambda index: rows[index].checkpoint_ts_ns)
    later_count = max(1, len(positions) // 3)
    positions = positions[-later_count:]
    return probability_metrics(
        [rows[index].label_yes for index in positions],
        [float(predictions[index]) for index in positions],
    )


def _matrix(rows: Sequence[FeatureRow], feature_names: Sequence[str]) -> list[list[float]]:
    matrix: list[list[float]] = []
    for row in rows:
        matrix.append([float(row.features.get(name, 0.0)) for name in feature_names])
    if not matrix or not feature_names:
        raise TrainingError("model matrix cannot be empty")
    return matrix


def _predict_classifier(model: object, matrix: Sequence[Sequence[float]]) -> list[float]:
    raw = model.predict_proba(matrix)[:, 1]
    return [min(1.0, max(0.0, float(value))) for value in raw]


def _kalshi_prior(row: FeatureRow) -> float:
    features = row.features
    if features.get("kalshi_quote_available", 0.0) > 0.0:
        value = features.get("kalshi_mid")
        if value is not None and math.isfinite(value) and 0.0 <= value <= 1.0:
            return float(value)
    if features.get("kalshi_trade_available", 0.0) > 0.0:
        value = features.get("kalshi_last_trade_yes")
        if value is not None and math.isfinite(value) and 0.0 <= value <= 1.0:
            return float(value)
    return 0.5


def _require_feature_schema(rows: Sequence[FeatureRow], names: Sequence[str]) -> None:
    required = set(names)
    for row in rows:
        if not required.issubset(row.features):
            missing = sorted(required - set(row.features))
            raise TrainingError(f"row {row.market_ticker} is missing trained feature {missing[0]}")


def _fold_group_rows(rows: Sequence[FeatureRow], group_order: Sequence[str], indices: Sequence[int]) -> tuple[FeatureRow, ...]:
    groups = [group_order[index] for index in indices]
    return _rows_for_groups(rows, groups)


def _structural_worker_count(
    *, platform: str | None = None, cpu_count: int | None = None,
) -> int:
    """Keep RAM/thermal headroom on consumer laptops.

    The Windows venv worker uses three *CPU* processes when there are at
    least eight logical CPUs. An explicit environment override (1-4) is
    available for benchmarking and low-memory systems. GPU training is NOT
    inferred just because a CUDA device exists.
    """
    system = sys.platform if platform is None else platform
    cpus = os.cpu_count() if cpu_count is None else cpu_count
    cpus = max(1, cpus or 1)
    configured = os.environ.get("KALSHI_TRAIN_STRUCTURAL_WORKERS", "").strip()
    maximum = min(4, cpus)
    if configured and configured.lower() != "auto":
        try:
            requested = int(configured)
        except ValueError as exc:
            raise TrainingError(
                "KALSHI_TRAIN_STRUCTURAL_WORKERS must be 1-4 or auto"
            ) from exc
        if requested < 1:
            raise TrainingError("KALSHI_TRAIN_STRUCTURAL_WORKERS must be positive")
        return min(requested, maximum)
    if system != "win32":
        return 1  # unchanged behavior in CI and headless research runs
    return min(maximum, 3 if cpus >= 8 else 2 if cpus >= 4 else 1)


def _structural_operation_progress(
    *, progress: Callable[[int, int, str], None] | None,
    completed_operations: int, total_operations: int,
) -> Callable[[str], None]:
    """Report real inner steps while the main operation remains at 38/44."""
    def report(detail: str) -> None:
        if progress is not None:
            progress(completed_operations, total_operations, detail)
    return report


def _structural_training(
    development_rows: Sequence[FeatureRow],
    development_groups: Sequence[str],
    splits: Sequence[WalkForwardSplit],
    *,
    seed: int,
    progress: Callable[[str], None] | None = None,
) -> tuple[structural.StructuralModel, dict[int, float], str]:
    from concurrent.futures import ProcessPoolExecutor
    from contextlib import nullcontext
    import multiprocessing

    first_fold = splits[0]
    selector_groups = tuple(first_fold.train_indices)
    if len(selector_groups) < 4:
        raise TrainingError("structural selection requires at least four early development groups")
    pivot = max(2, len(selector_groups) * 2 // 3)
    if pivot >= len(selector_groups):
        pivot = len(selector_groups) - 1
    selector_train = _fold_group_rows(development_rows, development_groups, selector_groups[:pivot])
    selector_validation = _fold_group_rows(development_rows, development_groups, selector_groups[pivot:])

    # Probe the actual history and exact simulation settings before selecting
    # CUDA. No CUDA dependency is loaded on CPU-only installations.
    from . import cuda_training
    probe_model = structural.StructuralModel.fit(
        selector_train, candidate="diffusion", seed=seed,
        simulations=STRUCTURAL_SIMULATIONS,
    )
    probe_rows = [
        row for row in selector_validation
        if is_evaluation_row(row)
    ][:24]
    probe_states = tuple(
        structural.structural_state_from_row(row) for row in probe_rows
    )
    gpu_backend = cuda_training.choose_structural_gpu_backend(
        probe_model, probe_states,
    )
    workers = 0 if gpu_backend is not None else _structural_worker_count()
    if progress is not None:
        if gpu_backend is not None:
            progress("CUDA GPU verified against CPU on historical BTC paths; "
                     "fitting structural models on NVIDIA GPU")
        else:
            progress(f"Structural fitting: {workers} CPU worker(s), verified original model settings")
    # Keep one pool for candidate selection and all walk-forward folds; creating
    # a new Windows spawn pool for every fold would waste seconds each time.
    pool = (
        ProcessPoolExecutor(
            max_workers=workers,
            mp_context=multiprocessing.get_context("spawn"),
        ) if workers > 1 else nullcontext(None)
    )
    with pool as executor:
        selection = structural.select_structural_model(
            selector_train, selector_validation, seed=seed,
            simulations=STRUCTURAL_SIMULATIONS,
            executor=executor, progress=progress, gpu_backend=gpu_backend,
        )
        candidate = selection.evidence.chosen_candidate
        if progress is not None:
            progress(f"Structural model selected: {candidate}; fitting chronological folds")
        oof: dict[int, float] = {}
        for fold_number, fold in enumerate(splits):
            training = _fold_group_rows(development_rows, development_groups, fold.train_indices)
            fitted = structural.StructuralModel.fit(
                training, candidate=candidate, seed=seed + fold_number,
                simulations=STRUCTURAL_SIMULATIONS,
            )
            validation_groups = {development_groups[index] for index in fold.validation_indices}
            eligible = [
                (index, row) for index, row in enumerate(development_rows)
                if _group(row) in validation_groups and is_evaluation_row(row)
            ]
            states = tuple(structural.structural_state_from_row(row) for _, row in eligible)
            if progress is not None:
                progress(f"Structural walk-forward fold {fold_number + 1}/{len(splits)}: "
                         f"{len(states)} rows")
            probabilities = structural.predict_probabilities(
                fitted, states, executor=executor, gpu_backend=gpu_backend,
                progress=(
                    lambda done, total, fold_idx=fold_number: progress(
                        f"Structural fold {fold_idx + 1}/{len(splits)}: "
                        f"{done}/{total} rows"
                    )
                ) if progress is not None else None,
            )
            for (index, _row), probability in zip(eligible, probabilities):
                oof[index] = probability
        if progress is not None:
            progress("Fitting final structural model after chronological validation")
        final_model = structural.StructuralModel.fit(
            development_rows, candidate=candidate, seed=seed,
            simulations=STRUCTURAL_SIMULATIONS,
        )
    return final_model, oof, candidate

def _disabled_residual(width: int) -> models.ResidualModel:
    return models.ResidualModel(
        intercept=0.0,
        coefficients=(0.0,) * width,
        feature_means=(0.0,) * width,
        feature_scales=(1.0,) * width,
        component_weight=0.0,
    )


def _residual_oof(
    rows: Sequence[FeatureRow],
    group_order: Sequence[str],
    splits: Sequence[WalkForwardSplit],
    feature_names: Sequence[str],
    *,
    seed: int,
) -> dict[int, float]:
    x = _matrix(rows, feature_names)
    prior = [_kalshi_prior(row) for row in rows]
    result: dict[int, float] = {}
    for fold_number, fold in enumerate(splits):
        train_groups = list(fold.train_indices)
        validation_groups = {group_order[index] for index in fold.validation_indices}
        if len(train_groups) < 3:
            continue
        inner_validation_count = max(1, len(train_groups) // 4)
        inner_train = train_groups[:-inner_validation_count]
        inner_validation = train_groups[-inner_validation_count:]
        train_positions = [index for index, row in enumerate(rows) if _group(row) in {group_order[i] for i in inner_train}]
        gate_positions = [index for index, row in enumerate(rows) if _group(row) in {group_order[i] for i in inner_validation}]
        predict_positions = [index for index, row in enumerate(rows) if _group(row) in validation_groups and is_evaluation_row(row)]
        if not train_positions or not gate_positions or not predict_positions:
            continue
        try:
            fitted = models.fit_residual_model(
                [x[index] for index in train_positions],
                [rows[index].label_yes for index in train_positions],
                [prior[index] for index in train_positions],
                [x[index] for index in gate_positions],
                [rows[index].label_yes for index in gate_positions],
                [prior[index] for index in gate_positions],
                seed=seed + fold_number,
            )
        except Exception:
            fitted = _disabled_residual(len(feature_names))
        values = fitted.predict([x[index] for index in predict_positions], [prior[index] for index in predict_positions])
        for index, value in zip(predict_positions, values):
            result[index] = value
    return result


def _final_residual(
    rows: Sequence[FeatureRow],
    group_order: Sequence[str],
    splits: Sequence[WalkForwardSplit],
    feature_names: Sequence[str],
    *,
    seed: int,
) -> models.ResidualModel:
    internal_holdout = set(splits[0].lockbox_indices)
    gate_groups = {group_order[index] for index in internal_holdout}
    train_positions = [index for index, row in enumerate(rows) if _group(row) not in gate_groups]
    gate_positions = [index for index, row in enumerate(rows) if _group(row) in gate_groups]
    x = _matrix(rows, feature_names)
    prior = [_kalshi_prior(row) for row in rows]
    try:
        return models.fit_residual_model(
            [x[index] for index in train_positions],
            [rows[index].label_yes for index in train_positions],
            [prior[index] for index in train_positions],
            [x[index] for index in gate_positions],
            [rows[index].label_yes for index in gate_positions],
            [prior[index] for index in gate_positions],
            seed=seed,
        )
    except Exception:
        return _disabled_residual(len(feature_names))


def _stacker_and_component_ablations(
    rows: Sequence[FeatureRow],
    historical_oof: Sequence[float | None],
    structural_oof: Mapping[int, float],
    residual_oof: Mapping[int, float],
) -> tuple[models.Stacker, artifact.AblationEvidence, artifact.AblationEvidence]:
    positions = [
        index
        for index, prediction in enumerate(historical_oof)
        if prediction is not None and index in structural_oof and index in residual_oof and is_evaluation_row(rows[index])
    ]
    positions.sort(key=lambda index: rows[index].checkpoint_ts_ns)
    if len(positions) < 6:
        raise TrainingError("insufficient aligned OOF rows for ensemble selection")
    holdout_count = max(2, len(positions) // 3)
    fit_positions = positions[:-holdout_count]
    holdout_positions = positions[-holdout_count:]

    def components(selected: Sequence[int]) -> dict[str, list[float]]:
        return {
            "kalshi_prior": [_kalshi_prior(rows[index]) for index in selected],
            "historical_ml": [float(historical_oof[index]) for index in selected],
            "structural": [float(structural_oof[index]) for index in selected],
            "residual_corrected": [float(residual_oof[index]) for index in selected],
        }

    fit_components = components(fit_positions)
    holdout_components = components(holdout_positions)
    fit_labels = [rows[index].label_yes for index in fit_positions]
    holdout_labels = [rows[index].label_yes for index in holdout_positions]

    full = models.fit_stacker(fit_components, fit_labels)
    full_metrics = probability_metrics(holdout_labels, full.predict({name: values for name, values in holdout_components.items() if full.weights.get(name, 0.0) > 0.0}))

    without_struct_fit = {name: values for name, values in fit_components.items() if name != "structural"}
    without_struct_holdout = {name: values for name, values in holdout_components.items() if name != "structural"}
    no_struct = models.fit_stacker(without_struct_fit, fit_labels)
    no_struct_metrics = probability_metrics(
        holdout_labels,
        no_struct.predict({name: values for name, values in without_struct_holdout.items() if no_struct.weights.get(name, 0.0) > 0.0}),
    )
    structural_evidence = _ablation_from_metrics("structural_component", full_metrics, no_struct_metrics)

    without_resid_fit = {name: values for name, values in fit_components.items() if name != "residual_corrected"}
    without_resid_holdout = {name: values for name, values in holdout_components.items() if name != "residual_corrected"}
    no_resid = models.fit_stacker(without_resid_fit, fit_labels)
    no_resid_metrics = probability_metrics(
        holdout_labels,
        no_resid.predict({name: values for name, values in without_resid_holdout.items() if no_resid.weights.get(name, 0.0) > 0.0}),
    )
    residual_evidence = _ablation_from_metrics("residual_component", full_metrics, no_resid_metrics)

    active_names = {"kalshi_prior", "historical_ml"}
    if structural_evidence.retained:
        active_names.add("structural")
    if residual_evidence.retained:
        active_names.add("residual_corrected")
    all_components = components(positions)
    final_components = {name: values for name, values in all_components.items() if name in active_names}
    final_labels = [rows[index].label_yes for index in positions]
    return models.fit_stacker(final_components, final_labels), structural_evidence, residual_evidence


def _ablation_from_metrics(name: str, full: ProbabilityMetrics, ablated: ProbabilityMetrics) -> artifact.AblationEvidence:
    full_snapshot = artifact.metric_snapshot(full)
    ablated_snapshot = artifact.metric_snapshot(ablated)
    nonworse = full.log_loss <= ablated.log_loss + 1e-12 and full.brier <= ablated.brier + 1e-12
    improved = full.log_loss < ablated.log_loss - 1e-6 or full.brier < ablated.brier - 1e-6
    retained = nonworse and improved
    return artifact.AblationEvidence(
        name=name,
        full_metrics=full_snapshot,
        ablated_metrics=ablated_snapshot,
        retained=retained,
        reason=(
            "later-period probability metrics improved with this family/component"
            if retained
            else "excluded because the family/component did not add later-period probability value"
        ),
    )


def _family_ablation(
    name: str,
    full: models.CandidateResults,
    ablated: models.CandidateResults,
    full_rows: Sequence[FeatureRow],
    ablated_rows: Sequence[FeatureRow],
) -> artifact.AblationEvidence:
    return _ablation_from_metrics(
        name,
        _later_metrics(full, full_rows),
        _later_metrics(ablated, ablated_rows),
    )


def _library_versions() -> dict[str, str]:
    versions = {"python": platform.python_version()}
    for package in ("pydantic", "numpy", "scikit-learn", "scipy", "xgboost-cpu", "pyarrow", "duckdb"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = "not-installed"
    return versions


def _training_config_hash(
    settings: BootstrapSettings, *, mistakes_only: bool = False, correct_only: bool = False,
) -> str:
    payload = {
        "model_version": MODEL_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "training_mode": ("correct-refresher-v1" if correct_only else "mistakes-only-v1" if mistakes_only else "bootstrap-baseline"),
        "settings": settings.model_dump(mode="json"),
        "structural_simulations": STRUCTURAL_SIMULATIONS,
        "minimum_historical_evaluation_seconds": MIN_HISTORICAL_EVALUATION_SECONDS,
        "single_classifier_signal_interactions": CAUSAL_INTERACTION_POLICY,
        "feature_ablations": ("external_btc_features", "kalshi_flow_features"),
        "component_ablations": ("structural_component", "residual_component", "xgboost_vs_lower_variance"),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _required_bundle_features(outcome_features: Sequence[str], dataset_features: Sequence[str]) -> tuple[str, ...]:
    available = set(dataset_features)
    virtual = set(CAUSAL_INTERACTION_FEATURE_NAMES)
    needed = set(outcome_features) | set(STRUCTURAL_FEATURES) | set(PRIOR_FEATURES)
    # New features are derived purely from pre-existing point-in-time columns
    # in both the historical loader and live builder, not from a second model.
    if needed & virtual and not set(CAUSAL_INTERACTION_SOURCE_NAMES).issubset(available):
        raise TrainingError("dataset missing causal multi-signal interaction source features")
    missing = sorted(needed - available - virtual)
    if missing:
        raise TrainingError(f"dataset lacks required live feature {missing[0]}")
    return tuple(sorted(needed))


def _validate_research_context(
    baseline: DatasetContext, proposed: DatasetContext,
    chronological_groups: Sequence[tuple[str, int, int]],
) -> None:
    """Fail closed on research-only historical fit, calibration, test overrides.

    This is not exposed by Train Now. It can only refit on the CURRENT existing
    development groups, strictly before the live model's separate calibration
    and untouched future evaluation cohorts. It does not read evaluation labels.
    """
    if (
        proposed.dataset_path != baseline.dataset_path
        or proposed.manifest_path != baseline.manifest_path
        or proposed.provenance_path != baseline.provenance_path
        or proposed.feature_names != baseline.feature_names
        or proposed.input_hashes != baseline.input_hashes
        or proposed.mistakes_only
        or bool(proposed.selected_tickers)
    ):
        raise TrainingError("research context provenance or feature hashes differ from verified dataset")
    plan = proposed.plan
    train, cal, test = (
        tuple(plan.development_groups),
        tuple(plan.calibration_groups),
        tuple(plan.lockbox_groups),
    )
    if not train or not cal or not test:
        raise TrainingError("research context requires train, calibration and test markets")
    all_ids = (*train, *cal, *test)
    if len(set(all_ids)) != len(all_ids):
        raise TrainingError("research context has chronological train/calibration/test overlap")
    allowed = set(baseline.plan.development_groups)
    if not set(all_ids).issubset(allowed):
        raise TrainingError("research context test/lockbox contains markets outside historical development")
    groups = {key: (int(start), int(end)) for key, start, end in chronological_groups}
    if not set(all_ids).issubset(groups):
        raise TrainingError("research context market metadata is missing")
    def extent(ids: tuple[str, ...]) -> tuple[int, int]:
        starts = [groups[key][0] for key in ids]
        ends = [groups[key][1] for key in ids]
        if any(groups[after][0] <= groups[before][1] for before, after in zip(ids, ids[1:])):
            raise TrainingError("research context has overlapping/nonchronological markets")
        return min(starts), max(ends)
    t0, t1 = extent(train)
    c0, c1 = extent(cal)
    e0, e1 = extent(test)
    if not t1 < c0 <= c1 < e0 <= e1:
        raise TrainingError("research context train/calibration/test chronology is invalid")
    if e1 >= baseline.plan.boundaries.calibration_start_ts_ns:
        raise TrainingError("research context test overlaps reserved current calibration/lockbox")
    boundary = plan.boundaries
    actual = (t0, t1, c0, c1, e0, e1)
    declared = (
        boundary.train_start_ts_ns, boundary.train_end_ts_ns,
        boundary.calibration_start_ts_ns, boundary.calibration_end_ts_ns,
        boundary.lockbox_start_ts_ns, boundary.lockbox_end_ts_ns,
    )
    if actual != declared:
        raise TrainingError("research context chronology boundary mismatch")


def build_experiment_bundle(
    root: Path, settings: BootstrapSettings, *, git_sha: str,
    mistakes_only: bool = False, correct_only: bool = False,
    progress: Callable[[int, int, str], None] | None = None,
    research_context: DatasetContext | None = None,
) -> artifact.ModelBundle:
    if research_context is None:
        context = _verified_context(root, mistakes_only=mistakes_only, correct_only=correct_only)
    else:
        if mistakes_only or correct_only:
            raise TrainingError("research context cannot override mistake/refresher training")
        baseline = _verified_context(root)
        _validate_research_context(baseline, research_context, _metadata_groups(baseline.dataset_path))
        context = research_context
    pre_lockbox_rows = _read_rows_before_lockbox(context)
    development_rows = _rows_for_groups(pre_lockbox_rows, context.plan.development_groups)
    calibration_rows = _rows_for_groups(pre_lockbox_rows, context.plan.calibration_groups)
    if mistakes_only or correct_only:
        selected_labels = dict(context.selected_labels)
        if set(context.plan.development_groups) != set(selected_labels):
            raise TrainingError("mistake-only train groups do not exactly match verified case labels")
        if any(row.label_yes != selected_labels[row.market_ticker] for row in development_rows):
            raise TrainingError("official mistake-case outcome does not match the causal dataset training label")
        if any(row.market_ticker not in selected_labels for row in development_rows):
            raise TrainingError("correct/confident market leaked into mistake-only training set")
        if len({row.label_yes for row in development_rows}) < 2:
            raise TrainingError("mistake-only training requires both ABOVE and BELOW settlement labels")
    if not development_rows or not calibration_rows:
        raise TrainingError("development/calibration partition is empty")
    if any(_group(row) in set(context.plan.lockbox_groups) for row in pre_lockbox_rows):
        raise TrainingError("lockbox group entered training materialization")

    leakage = audit_dataset_rows((*development_rows, *calibration_rows))
    if not leakage.passed:
        raise TrainingError("development/calibration leakage audit failed")
    splits = _development_splits(development_rows, context.plan.development_groups)

    # Four candidate passes, each with one actual fit per candidate/fold
    # plus final fits, followed by eight completed model assembly operations.
    # These are real operation counts, never an estimated time percentage.
    candidate_batch_total = (len(splits) + 1) * len(models.CANDIDATE_NAMES)
    fit_total = candidate_batch_total * 4 + 8
    fit_completed = 0

    def mark(detail: str) -> None:
        nonlocal fit_completed
        fit_completed += 1
        if progress is not None:
            progress(fit_completed, fit_total, detail)

    def fit_candidates(rows: Sequence[FeatureRow], family: str) -> models.CandidateResults:
        nonlocal fit_completed
        start = fit_completed
        if progress is None:
            result = models.train_candidate_models(rows, splits, seed=settings.random_seed)
        else:
            def on_candidate(completed: int, total: int, detail: str) -> None:
                if total != candidate_batch_total:
                    raise TrainingError("candidate fit operation count changed unexpectedly")
                progress(start + completed, fit_total, f"{family}: {detail}")
            result = models.train_candidate_models(
                rows, splits, seed=settings.random_seed, progress=on_candidate,
            )
        fit_completed = start + candidate_batch_total
        return result

    if progress is not None:
        progress(0, fit_total, "Preparing verified training partitions and feature rows")
    mark("Prepared leakage-safe training partitions")
    full_result = fit_candidates(development_rows, "Full feature set")
    no_btc_rows = _filtered_rows(development_rows, remove_btc=True)
    no_btc_result = fit_candidates(no_btc_rows, "Without external BTC features")
    btc_ablation = _family_ablation("external_btc_features", full_result, no_btc_result, development_rows, no_btc_rows)

    no_flow_rows = _filtered_rows(development_rows, remove_kalshi_flow=True)
    no_flow_result = fit_candidates(no_flow_rows, "Without Kalshi flow features")
    flow_ablation = _family_ablation("kalshi_flow_features", full_result, no_flow_result, development_rows, no_flow_rows)

    remove_btc = not btc_ablation.retained
    remove_flow = not flow_ablation.retained
    active_rows = _filtered_rows(development_rows, remove_btc=remove_btc, remove_kalshi_flow=remove_flow)
    active_result = fit_candidates(active_rows, "Selected active features")

    lower_variance = min(
        ("logistic", "hist_gradient_boosting"),
        key=lambda name: (_later_metrics(active_result, active_rows, name).log_loss, _later_metrics(active_result, active_rows, name).brier),
    )
    xgb_ablation = _ablation_from_metrics(
        "xgboost_vs_lower_variance",
        _later_metrics(active_result, active_rows, "xgboost"),
        _later_metrics(active_result, active_rows, lower_variance),
    )
    outcome_name = "xgboost" if xgb_ablation.retained else lower_variance
    outcome_model = active_result.final_models[outcome_name]
    logistic_model = active_result.final_models["logistic"]
    outcome_features = active_result.feature_names
    mark("Selected candidate model and feature ablations")

    structural_model, structural_oof, structural_name = _structural_training(
        development_rows,
        context.plan.development_groups,
        splits,
        seed=settings.random_seed,
        progress=_structural_operation_progress(
            progress=progress,
            completed_operations=fit_completed,
            total_operations=fit_total,
        ),
    )
    mark("Fitted structural model and out-of-fold predictions")
    residual_oof = _residual_oof(
        active_rows,
        context.plan.development_groups,
        splits,
        outcome_features,
        seed=settings.random_seed,
    )
    mark("Fitted residual out-of-fold corrections")
    final_residual = _final_residual(
        active_rows,
        context.plan.development_groups,
        splits,
        outcome_features,
        seed=settings.random_seed,
    )
    mark("Fitted final residual correction")
    historical_oof = active_result.oof_predictions[outcome_name]
    stacker, structural_ablation, residual_ablation = _stacker_and_component_ablations(
        active_rows,
        historical_oof,
        structural_oof,
        residual_oof,
    )
    mark("Fitted stacking ensemble and component ablations")

    evaluation_calibration_rows = tuple(row for row in calibration_rows if is_evaluation_row(row))
    if len(evaluation_calibration_rows) < 6 or len({row.label_yes for row in evaluation_calibration_rows}) < 2:
        raise TrainingError("calibration partition lacks enough causally evaluable rows/classes")
    required_features = _required_bundle_features(outcome_features, context.feature_names)
    _require_feature_schema(evaluation_calibration_rows, required_features)
    calibration_x = _matrix(evaluation_calibration_rows, outcome_features)
    prior_p = [_kalshi_prior(row) for row in evaluation_calibration_rows]
    historical_p = _predict_classifier(outcome_model, calibration_x)
    logistic_p = _predict_classifier(logistic_model, calibration_x)
    # Only move the original seeded structural path propagation to CUDA if
    # independently measured faster AND exactly equal to the original CPU.
    structural_p = _calibration_structural_scores(
        structural_model, evaluation_calibration_rows,
        progress=(
            lambda done, total: progress(
                fit_completed, fit_total,
                f"Calibration structural paths: {done}/{total} rows scored",
            )
        ) if progress is not None else None,
    )
    residual_p = final_residual.predict(calibration_x, prior_p)
    components = {
        "kalshi_prior": prior_p,
        "historical_ml": historical_p,
        "structural": structural_p,
        "residual_corrected": residual_p,
    }
    active_components = {name: values for name, values in components.items() if stacker.weights.get(name, 0.0) > 0.0}
    uncalibrated = stacker.predict(active_components)
    calibrator = calibration.fit_calibrator(uncalibrated, [row.label_yes for row in evaluation_calibration_rows])
    calibrated = calibrator.predict(uncalibrated)
    mark("Fitted independent calibration mapping")
    labels = [row.label_yes for row in evaluation_calibration_rows]

    pipeline = FittedBootstrapPipeline(
        outcome_feature_names=outcome_features,
        required_feature_names=required_features,
        outcome_model_name=outcome_name,
        outcome_model=outcome_model,
        logistic_model=logistic_model,
        structural_model=structural_model,
        residual_model=final_residual,
        stacker=stacker,
        calibrator=calibrator,
    )
    payload = pickle.dumps(pipeline, protocol=5)
    payload_hash = hashlib.sha256(payload).hexdigest()

    metrics = {
        "candidate": artifact.metric_snapshot(probability_metrics(labels, calibrated)),
        "kalshi_prior": artifact.metric_snapshot(probability_metrics(labels, prior_p)),
        "structural": artifact.metric_snapshot(probability_metrics(labels, structural_p)),
        "logistic": artifact.metric_snapshot(probability_metrics(labels, logistic_p)),
        "naive_50": artifact.metric_snapshot(probability_metrics(labels, [0.5] * len(labels))),
    }
    ablations = (btc_ablation, flow_ablation, structural_ablation, residual_ablation, xgb_ablation)
    excluded_families = tuple(
        name
        for name, evidence in (
            ("external_btc_features", btc_ablation),
            ("kalshi_flow_features", flow_ablation),
        )
        if not evidence.retained
    )
    excluded_components = tuple(
        name
        for name, evidence in (
            ("structural_component", structural_ablation),
            ("residual_component", residual_ablation),
            ("xgboost", xgb_ablation),
        )
        if not evidence.retained
    )
    component_identities = (
        artifact.ComponentIdentity(name="kalshi_prior", kind="benchmark", identity="kalshi_mid_with_trade_fallback", weight=stacker.weights.get("kalshi_prior", 0.0)),
        artifact.ComponentIdentity(name="structural", kind="structural", identity=structural_name, weight=stacker.weights.get("structural", 0.0)),
        artifact.ComponentIdentity(name="historical_ml", kind="model", identity=outcome_name, weight=stacker.weights.get("historical_ml", 0.0)),
        artifact.ComponentIdentity(name="residual_corrected", kind="residual", identity="fixed_unit_kalshi_logit_offset", weight=stacker.weights.get("residual_corrected", 0.0)),
        artifact.ComponentIdentity(name="stacker", kind="stacker", identity="nonnegative_simplex", weight=1.0),
        artifact.ComponentIdentity(name="calibrator", kind="calibrator", identity=calibrator.method, weight=1.0),
    )
    finding_codes = tuple(sorted({finding.code for finding in leakage.findings}))
    bundle = artifact.ModelBundle(
        stage="experiment",
        model_version=MODEL_VERSION,
        git_sha=git_sha,
        random_seed=settings.random_seed,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        feature_names=required_features,
        boundaries=context.plan.boundaries,
        input_hashes=context.input_hashes,
        training_config_hash=_training_config_hash(
            settings, mistakes_only=mistakes_only, correct_only=correct_only,
        ),
        library_versions=_library_versions(),
        components=component_identities,
        calibration_method=calibrator.method,
        leakage_audit=artifact.LeakageEvidence(
            passed=leakage.passed,
            finding_count=leakage.finding_count,
            finding_codes=finding_codes,
        ),
        metrics=metrics,
        ablations=ablations,
        excluded_feature_families=excluded_families,
        excluded_components=excluded_components,
        serialized_pipeline_b64=base64.b64encode(payload).decode("ascii"),
        serialized_pipeline_sha256=payload_hash,
    )
    mark("Sealed fitted experiment bundle for independent holdout evaluation")
    if fit_completed != fit_total:
        raise TrainingError("model fitting progress operation count mismatch")
    return bundle


def partition_row_counts(
    root: Path, boundaries: artifact.SplitBoundaries, *,
    selected_training_markets: tuple[str, ...] = (),
) -> tuple[int, int, int]:
    """Metadata-only counts. In mistake-only mode, count ONLY selected train rows."""
    try:
        import pyarrow as pa
        import pyarrow.compute as pc
        import pyarrow.parquet as pq

        columns = ["checkpoint_ts_ns", "market_ticker"] if selected_training_markets else ["checkpoint_ts_ns"]
        table = pq.read_table(_dataset_paths(root)[0], columns=columns)
        column = table["checkpoint_ts_ns"]
        train_mask = pc.less_equal(column, boundaries.train_end_ts_ns)
        if selected_training_markets:
            train_mask = pc.and_(
                train_mask,
                pc.is_in(table["market_ticker"], value_set=pa.array(selected_training_markets)),
            )
        train = pc.sum(train_mask).as_py() or 0
        calibration_count = pc.sum(
            pc.and_(
                pc.greater_equal(column, boundaries.calibration_start_ts_ns),
                pc.less_equal(column, boundaries.calibration_end_ts_ns),
            )
        ).as_py() or 0
        lockbox = pc.sum(
            pc.and_(
                pc.greater_equal(column, boundaries.lockbox_start_ts_ns),
                pc.less_equal(column, boundaries.lockbox_end_ts_ns),
            )
        ).as_py() or 0
        return int(train), int(calibration_count), int(lockbox)
    except Exception:
        return 0, 0, 0