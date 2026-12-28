"""On-demand command for the seasonal companion."""
from __future__ import annotations

from pathlib import Path

from icml.seasonal.pipeline import build_seasonal


def run(folder: Path, args) -> int:
    """Execute independently of update and forecast."""
    if args.export_xlsx:
        from icml.seasonal.excel import export_excel
        if args.verify or args.plot or args.compare:
            raise ValueError("Choose only one operation")
        out = args.output or args.export_xlsx.with_name(args.export_xlsx.name+"_xlsx")
        report = export_excel(args.export_xlsx, out)
        print(f"Excel companion: {out}; {report['rows']} rows")
        return 0
    if args.compare:
        from icml.seasonal.verify import revisions
        if args.verify or args.plot:
            raise ValueError("Choose only one operation")
        previous, current = args.compare
        print(revisions(previous, current, args.output or current.with_name(current.name+"_revisions") / "revisions.csv"))
        return 0
    if args.verify or args.plot:
        from icml.seasonal.verify import verify, plot_national
        if args.verify and args.plot:
            raise ValueError("Choose verification or plotting")
        if args.verify:
            print(verify(args.verify))
        else:
            print(plot_national(args.plot, args.output or args.plot.with_name(args.plot.name+"_plots")))
        return 0
    universes = ("census", "geih") if args.universe == "both" else (args.universe,)
    output = args.output or folder.parent / (folder.name + "_seasonal")
    report = build_seasonal(folder, output, universes=universes, registry_path=args.registry,
                            exe=args.x13, method=args.method, workers=args.workers,
                            excel=args.format=="both", reconciliation=args.reconciliation, refine_models=args.refine_models)
    print(f"Seasonal companion: {output}")
    print(f"{report['status']}; {report['model_count']} series; "
          f"{report['residual_flags']} residual-seasonality flags (review diagnostics)")
    return 0
