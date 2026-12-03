"""Optional bridge from the ICML CLI to a Forecast Lab installation."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path

from icml.cli._common import EXIT_ACTION, EXIT_ERROR, EXIT_OK


def register_options(parser: argparse.ArgumentParser) -> None:
    """Add the optional Forecast Lab engine and its arguments."""
    parser.add_argument(
        "--engine",
        choices=("legacy", "lab"),
        default="legacy",
        help="Forecast engine (default: legacy Holt-Winters)",
    )
    parser.add_argument("--output", type=Path, help="New Forecast Lab output folder")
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
        "--extra-models", nargs="+", help="Additional Forecast Lab candidates",
    )
    parser.add_argument(
        "--audit-intervals", action="store_true", help="Audit 80/95 percent intervals",
    )
    parser.add_argument(
        "--reconcile", action="store_true", help="Audit and export coherent forecasts",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Show the operation without running it",
    )


def validate_legacy_options(args: argparse.Namespace) -> None:
    """Reject Forecast Lab options that the legacy engine cannot apply."""
    if any((args.output, args.lab_python, args.lab_source, args.extra_models,
            args.audit_intervals, args.reconcile)):
        raise ValueError("Forecast Lab options require --engine lab.")


def run(folder: Path, args: argparse.Namespace) -> int:
    """Run Forecast Lab against a delivery without editing that delivery."""
    if args.force or args.fit_years is not None:
        raise ValueError("--force and --fit-years apply only to --engine legacy.")
    if not 1 <= args.horizon <= 18:
        raise ValueError("Forecast Lab supports horizons from 1 to 18 months.")
    if args.reconcile and (not args.audit_intervals or args.horizon < 6):
        raise ValueError("--reconcile requires --audit-intervals and at least 6 months.")

    folder = folder.resolve()
    if not (folder / "MANIFEST.json").is_file():
        raise FileNotFoundError(f"Delivery manifest not found in {folder}")
    output = (args.output or folder.with_name(f"{folder.name}_forecast_lab")).resolve()
    if output.is_relative_to(folder):
        raise ValueError("Forecast Lab output must be outside the delivery.")
    if output.exists():
        print(f"{output} already exists. Choose a new --output folder.", file=sys.stderr)
        return EXIT_ACTION

    python = args.lab_python.resolve() if args.lab_python else Path(sys.executable)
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
