"""Unified forecast CLI with a built-in Lab and an optional external compatibility route."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path
import json
import tempfile

from icml.cli._common import EXIT_ACTION, EXIT_ERROR, EXIT_OK


def register_options(parser: argparse.ArgumentParser) -> None:
    """Add Forecast Lab and backwards-compatible options."""
    parser.add_argument(
        "--engine",
        choices=("legacy", "lab"),
        default="lab",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--output", type=Path, help="Destination for forecasts (default: <delivery>_forecasts)")
    parser.add_argument(
        "--lab-python",
        type=Path,
        help="Python executable in the Forecast Lab environment",
    )
    parser.add_argument(
        "--lab-source",
        type=Path,
        help="Forecast Lab src folder when running directly from a checkout",
    )
    parser.add_argument(
        "--models", nargs="+", help="Override the built-in candidate list (e.g. icml_hw).",
    )
    parser.add_argument(
        "--extra-models", nargs="+", help="Add candidates (built-in: ets, theta, arima, sarima).",
    )
    parser.add_argument(
        "--audit-intervals", action="store_true", help="Calibrate 80/95 percent intervals using earlier rolling origins",
    )
    parser.add_argument(
        "--reconcile", action="store_true", help="Export coherent rate policies alongside the point forecasts",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Show the operation without running it",
    )


def run(folder: Path, args: argparse.Namespace) -> int:
    """Run the embedded Lab unless an external environment is explicitly selected."""
    if args.lab_python or args.lab_source:
        if args.engine == "legacy" or args.models:
            raise ValueError("--engine legacy and --models apply to the built-in Lab.")
        return run_external(folder, args)

    from icml.forecast import DEFAULT_MODELS, FORECAST_SUFFIX, MODELS, forecast_delivery

    fit_years = args.fit_years if args.fit_years is not None else 10
    initial = args.models or (("icml_hw",) if args.engine == "legacy" else DEFAULT_MODELS)
    models = tuple(dict.fromkeys([*initial, *(args.extra_models or [])]))
    if not 1 <= args.horizon <= 18 or fit_years < 3:
        raise ValueError("Use a forecast horizon of 1–18 months and at least three fit years.")
    invalid = sorted(set(models) - set(MODELS))
    if invalid:
        raise ValueError(f"Unknown built-in forecast model(s): {', '.join(invalid)}. Choose from {', '.join(MODELS)}")

    folder = folder.resolve()
    if not (folder / "MANIFEST.json").is_file():
        raise FileNotFoundError(f"Delivery manifest not found in {folder}")
    output = (args.output or folder.with_name(f"{folder.name}{FORECAST_SUFFIX}")).resolve()
    if output.is_relative_to(folder) or folder.is_relative_to(output):
        raise ValueError("Forecast output must be outside the delivery and cannot contain it.")
    if args.dry_run:
        print(f"Forecast Lab: {folder} -> {output} ({args.horizon} months; models: {', '.join(models)})")
        return EXIT_OK
    if output.exists() and not args.force:
        print(f"{output} already exists. Use --force to replace a compatible forecast export.", file=sys.stderr)
        return EXIT_ACTION

    def calculate(destination: Path) -> dict:
        options = {}
        if args.audit_intervals:
            options["audit_intervals"] = True
        if args.reconcile:
            options["reconcile"] = True
        return forecast_delivery(folder, horizon=args.horizon, fit_years=fit_years,
                                 output=destination, models=models, **options)

    if output.exists():
        marker = output / "FORECAST_SUMMARY.json"
        allowed = {"forecasts.csv", "forecasts_EXPERIMENTAL.csv", "model_scores.csv",
                   "skipped_series.csv", "FORECAST_SUMMARY.json", "coherent_forecasts.csv",
                   "coherence_diagnostics.csv"}
        source = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
        if (not marker.is_file()
                or set(x.name for x in output.iterdir()) - allowed
                or json.loads(marker.read_text(encoding="utf-8")).get("run_id") != source["run_id"]
                or output == folder.parent):
            raise ValueError("--force only replaces a forecast folder for this same delivery.")
        with tempfile.TemporaryDirectory(prefix=".forecast-replace-", dir=output.parent) as work:
            replacement = Path(work) / "new"
            summary = calculate(replacement)
            backup = Path(work) / "previous"
            output.rename(backup)
            try:
                replacement.rename(output)
            except OSError:
                backup.rename(output)
                raise
    else:
        summary = calculate(output)
    print(f"Forecast Lab: {summary['series_forecast']} series forecast, "
          f"{summary['series_skipped']} skipped -> {output}")
    return EXIT_OK


def run_external(folder: Path, args: argparse.Namespace) -> int:
    """Run Forecast Lab against a delivery without editing that delivery."""
    if args.force or args.fit_years is not None:
        raise ValueError("--force and --fit-years apply only to the built-in Lab.")
    if not 1 <= args.horizon <= 18:
        raise ValueError("Forecast Lab supports horizons from 1 to 18 months.")
    if args.reconcile and (not args.audit_intervals or args.horizon < 6):
        raise ValueError("--reconcile requires --audit-intervals and at least 6 months.")

    folder = folder.resolve()
    if not (folder / "MANIFEST.json").is_file():
        raise FileNotFoundError(f"Delivery manifest not found in {folder}")
    output = (args.output or folder.with_name(f"{folder.name}_forecast_lab")).resolve()
    if output.is_relative_to(folder) or folder.is_relative_to(output):
        raise ValueError("Forecast Lab output must be outside the delivery.")
    if output.exists():
        print(f"{output} already exists. Choose a new --output folder.", file=sys.stderr)
        return EXIT_ACTION

    python = args.lab_python.absolute() if args.lab_python else Path(sys.executable)
    if not python.is_file():
        raise FileNotFoundError(f"Forecast Lab Python not found: {python}")
    env = os.environ.copy()
    if args.lab_source:
        source = args.lab_source.resolve()
        if not (source / "icml_forecast" / "operational" / "__main__.py").is_file():
            raise FileNotFoundError(f"Forecast Lab source not found under {source}")
        previous = env.get("PYTHONPATH")
        env["PYTHONPATH"] = os.pathsep.join([str(source), previous] if previous else [str(source)])
    command = [
        str(python), "-m", "icml_forecast.operational", str(folder),
        "--output", str(output), "--horizon", str(args.horizon),
    ]
    if args.audit_intervals:
        command.append("--audit-intervals")
    if args.reconcile:
        command.append("--reconcile")
    if args.extra_models:
        command.extend(["--extra-models", *args.extra_models])
    if args.dry_run:
        print(subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command))
        if args.lab_source:
            print(f"Forecast Lab source: {args.lab_source.resolve()}")
        return EXIT_OK

    try:
        return subprocess.run(command, env=env, check=False).returncode
    except OSError as exc:
        print(f"Could not start Forecast Lab: {exc}", file=sys.stderr)
        return EXIT_ERROR
