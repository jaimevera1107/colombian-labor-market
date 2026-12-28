"""Memory-conscious Excel export of the verified seasonal companion."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from icml.delivery.builder import sha256_file


def write_table_xlsx(frame: pd.DataFrame, path: Path) -> None:
    """Write one table as numeric cells and text identifiers, without a full workbook in memory."""
    if len(frame) >= 1_048_576 or len(frame.columns) > 16_384:
        raise ValueError("Seasonal table exceeds Excel worksheet dimensions")
    if path.exists():
        raise FileExistsError(path)
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Seasonal")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(frame.columns))}{len(frame)+1}"
    header = []
    for name in frame.columns:
        cell = WriteOnlyCell(ws, value=str(name))
        cell.font = Font(color="FFFFFF",bold=True)
        cell.fill = PatternFill("solid",fgColor="006D77")
        header.append(cell)
    ws.append(header)
    # Vectorized object conversion keeps NaN as blank and numeric values numeric.
    vals = frame.astype(object).where(pd.notna(frame), None)
    for row in vals.itertuples(index=False,name=None):
        ws.append(row)
    wb.save(path)
    wb.close()


def verify_table_xlsx(path: Path, rows: int, columns: list[str]) -> None:
    """Read back the complete worksheet, verifying rows and headers."""
    wb = load_workbook(path,read_only=True,data_only=True)
    try:
        ws=wb["Seasonal"]
        it=ws.iter_rows(values_only=True)
        if tuple(next(it)) != tuple(columns):
            raise ValueError(f"Incorrect Excel headers: {path.name}")
        if sum(1 for _ in it) != rows:
            raise ValueError(f"Incorrect Excel row count: {path.name}")
    finally:
        wb.close()


def export_excel(folder: Path, output: Path) -> dict:
    """Export from already fitted CSVs; never repeat calibration or reconciliation."""
    from icml.seasonal.verify import verify

    folder,output=folder.resolve(),output.resolve()
    if output.exists() or output.is_relative_to(folder):
        raise ValueError("Use a new Excel destination outside the seasonal companion")
    source=verify(folder)
    manifest=json.loads((folder/"SEASONAL_MANIFEST.json").read_text(encoding="utf8"))
    output.parent.mkdir(parents=True,exist_ok=True)
    entries=[]
    with tempfile.TemporaryDirectory(prefix=".icml-seasonal-xlsx-",dir=output.parent) as temp:
        stage=Path(temp)/"result"
        stage.mkdir()
        for row in manifest["outputs"]:
            if not row["path"].endswith(".csv"):
                continue
            src=folder/row["path"]
            dst=(stage/row["path"]).with_suffix(".xlsx")
            dst.parent.mkdir(parents=True,exist_ok=True)
            frame=pd.read_csv(src,dtype={"period":str,"dep_code":str,"city_code":str,"sector_code":str})
            write_table_xlsx(frame,dst)
            verify_table_xlsx(dst,len(frame),frame.columns.tolist())
            entries.append({"path":dst.relative_to(stage).as_posix(),"rows":len(frame),
                            "sha256":sha256_file(dst),"source_sha256":row["sha256"]})
            print(f"  Excel verified: {dst.name} ({len(frame)} rows)",flush=True)
        result={"schema":"icml.seasonal.excel.v1","cutoff":source["cutoff"],"source_manifest_sha256":
                sha256_file(folder/"SEASONAL_MANIFEST.json"),"rows":sum(r["rows"] for r in entries),
                "files":entries}
        (stage/"EXCEL_MANIFEST.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
        if output.exists():
            raise FileExistsError(output)
        stage.rename(output)
    return result
