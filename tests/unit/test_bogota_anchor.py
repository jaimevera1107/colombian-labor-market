from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from openpyxl import Workbook

from icml.sectoral.bogota_anchor import (
    SECTORS, SOURCE_ROWS, ANCHOR, read_windows, correct, fit_monthly,
)


def _annex(path):
    wb=Workbook()
    s=wb.active
    s.title="Ocupados 23 Ciudades_rama_Trim"
    s.append(["BOGOTÁ D.C."])
    s.append(["Concepto",2024,None,None,2025,None])
    s.append([None,"Oct - Dic","Nov 24 - Ene 25","Dic 24 - Feb 25","Ene - Mar","Feb - Abr"])
    s.append([])
    shares={k:1/15 for k in SECTORS}
    shares["A"]=.02
    shares["H"]=.12
    shares["I"]=.07
    shares["O_P_Q"]+=1-sum(shares.values())
    s.append(["Población ocupada"]+[100.]*5)
    for k,label in SOURCE_ROWS:
        s.append([label]+[100*shares[k]]*5)
    wb.save(path)
    return shares


def test_rolling_calendar_and_transport_lodging_mapping(tmp_path):
    path=tmp_path/"annex.xlsx"
    _annex(path)
    result=read_windows(path,"2025-04")
    assert list(result.index)==["2025-01","2025-02","2025-03","2025-04"]
    assert result.loc["2025-01","H"]==pytest.approx(12000)
    assert result.loc["2025-01","I"]==pytest.approx(7000)
    with pytest.raises(ValueError,match="Missing or duplicate"):
        read_windows(path,"2025-05")


def test_monthly_fit_nonnegative_and_capped():
    target=np.tile([.8,.2],(5,1))
    cap=np.tile([.6,1],(5,1))
    x=fit_monthly(target,np.eye(5),cap,np.zeros_like(target))
    np.testing.assert_allclose(x,np.tile([.6,.4],(5,1)),atol=1e-9)


def test_every_margin_and_frozen_rows(tmp_path):
    annex=tmp_path/"annex.xlsx"
    true=_annex(annex)
    periods=list(pd.period_range("2024-11","2025-04",freq="M").astype(str))
    rows=[]
    for p in periods:
        for dep in range(1,34):
            share=np.array([true[s] for s in SECTORS]) if dep==11 and p<"2025-01" else np.full(15,1/15)
            if p>="2025-01" and dep==11:
                share[0]+=.12;share[1]-=.04;share[2]-=.04;share[3]-=.04
            for s,v in zip(SECTORS,share):
                rows.append((p,dep,s,v,v*100000,v*90000,"OLD","OLD","OLD"))
    d=pd.DataFrame(rows,columns=["period","dep_code","sector_code","sector_share","employed_full_sector","employed_represented_sector_proxy","territorial_prior_status","national_source_status","annual_anchor_status"])
    n=d.groupby(["period","sector_code"],as_index=False).agg(occupied_full=("employed_full_sector","sum"),occupied_represented_department_proxy=("employed_represented_sector_proxy","sum"))
    n["share_full"]=n.occupied_full/n.groupby("period").occupied_full.transform("sum")
    n["share_represented_department_proxy"]=n.occupied_represented_department_proxy/n.groupby("period").occupied_represented_department_proxy.transform("sum")
    d.to_csv(tmp_path/"d.csv",index=False);n.to_csv(tmp_path/"n.csv",index=False)
    out=tmp_path/"corrected"
    report=correct(tmp_path/"d.csv",tmp_path/"n.csv",annex,"2025-04",out)
    assert report["rolling_mae_pp_after"]<report["rolling_mae_pp_before"]
    a=pd.read_csv(tmp_path/"d.csv",dtype=str)
    b=pd.read_csv(out/"sectorial_departamental.csv",dtype=str)
    pd.testing.assert_frame_equal(a[a.period<"2025-01"],b[b.period<"2025-01"])
    x=b.assign(employed_full_sector=b.employed_full_sector.astype(float),
               employed_represented_sector_proxy=b.employed_represented_sector_proxy.astype(float))
    for g in (["period","dep_code"],["period","sector_code"]):
        np.testing.assert_allclose(x.groupby(g).employed_full_sector.sum().to_numpy(),
                                   a.assign(employed_full_sector=a.employed_full_sector.astype(float)).groupby(g).employed_full_sector.sum().to_numpy(),atol=1e-4)
    assert set(b[(b.period>="2025-01") & b.dep_code.eq("11")].annual_anchor_status)=={ANCHOR}
    assert (out/"BOGOTA_ANCHOR_AUDIT.json").is_file()
    # Later update: previous frozen windows are read as fixed contributions.
    later=tmp_path/"later"
    correct(tmp_path/"d.csv",tmp_path/"n.csv",annex,"2025-04",later,first="2025-04")
    c=pd.read_csv(later/"sectorial_departamental.csv",dtype=str)
    pd.testing.assert_frame_equal(a[a.period<"2025-04"],c[c.period<"2025-04"])
