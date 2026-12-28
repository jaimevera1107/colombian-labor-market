from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from icml.seasonal.engine import adjust_series, seasonal_signal
from icml.seasonal.pipeline import reconcile_labor, reconcile_sector, reconcile_formality


def test_synthetic_seasonality_and_frozen_refit():
    periods = pd.period_range("1993-01", periods=360, freq="M")
    t = np.arange(len(periods))
    y = (500 + t)*np.exp(.15*np.sin(t*2*np.pi/12))
    result, spec, _ = adjust_series(y, periods, "2001-01", None, ("none","stl13"), None)
    assert spec["method"] == "stl13"
    mask = periods >= "2001-01"
    assert seasonal_signal(result[mask], periods[mask].month.to_numpy()) < .02
    same, same_spec, _ = adjust_series(y, periods, "2001-01", spec, (), None)
    np.testing.assert_allclose(result, same)
    assert spec == same_spec
    extended = periods.append(pd.period_range(periods[-1]+1, periods=1, freq="M"))
    _, monthly, _ = adjust_series(np.r_[y, y[-12]*1.01], extended, "2001-01", spec, (), None)
    assert monthly == spec


def test_no_model_is_trained_on_early_perturbation():
    periods = pd.period_range("1993-01", periods=360, freq="M")
    t = np.arange(len(periods))
    y = (500 + t)*np.exp(.12*np.cos(t*2*np.pi/12))
    a, m, _ = adjust_series(y,periods,"2001-01",None,("none","stl7"),None)
    y[:96] *= 10
    b, n, _ = adjust_series(y,periods,"2001-01",None,("none","stl7"),None)
    np.testing.assert_allclose(a[96:],b[96:])
    assert m["method"] == n["method"]


def test_missing_month_fails():
    periods=pd.period_range("2001-01",periods=80,freq="M").delete(20)
    with pytest.raises(ValueError, match="missing"):
        adjust_series(np.ones(79),periods,"2001-01",None,("none",),None)


def test_zero_denominators_and_accounting():
    g=pd.DataFrame({"population":[100.,0.],"working_age":[70.,0.],"labor_force":[50.,0.],
                    "employed":[40.,0.],"formal":[20.,0.],"informal":[20.,0.],
                    "unemployed":[10.,0.],"inactive":[20.,0.],
                    "formal_sa":[50.,0.],"informal_sa":[50.,0.],
                    "unemployed_sa":[20.,0.],"inactive_sa":[30.,0.]})
    h=reconcile_labor(g)
    np.testing.assert_allclose(h.formal_sa+h.informal_sa,h.employed_sa)
    np.testing.assert_allclose(h.employed_sa+h.unemployed_sa,h.labor_force_sa)
    assert h.working_age_sa.iloc[0] == pytest.approx(100.)
    assert np.isnan(h.informality_rate_sa.iloc[1])


def test_sector_bridge_and_closure():
    from icml.sectoral.formality import BRIDGE
    keys=list(BRIDGE)
    d=pd.DataFrame({"period":["2026-09"],"dep_code":["05"],"employed_sa":[300.],"informal_sa":[120.]})
    s=pd.DataFrame({"period":"2026-09","dep_code":"05","sector_code":keys,
                    "employed_sector":np.arange(len(keys),dtype=float)+1,
                    "employed_sector_sa":np.arange(len(keys),dtype=float)+2})
    s=reconcile_sector(s,d)
    groups=sorted(set(BRIDGE.values()))
    p=pd.DataFrame({"period":"2026-09","dep_code":"05","sector_code":groups,"employed":10.,
                    "formal":6.,"informal":4.,"formal_sa":5.,"informal_sa":5.})
    p=reconcile_formality(p,s,d)
    assert p.employed_sa.sum() == pytest.approx(300.)
    assert p.informal_sa.sum() == pytest.approx(120.)
    assert p.formal_sa.sum() == pytest.approx(180.)
    assert "SIN_MAPEO" in set(p.sector_code)


def test_hybrid_policy_frozen_and_legacy_compatible():
    from icml.seasonal.pipeline import resolve_reconciliation
    assert resolve_reconciliation(None,"auto") == "hybrid-v2"
    assert resolve_reconciliation({},"auto") == "direct-v1"
    assert resolve_reconciliation({"reconciliation":"hybrid-v2"},"auto") == "hybrid-v2"
    assert resolve_reconciliation({},"hybrid-v2") == "hybrid-v2"
    with pytest.raises(ValueError,match="policy"):
        resolve_reconciliation({"reconciliation":"invalid"},"auto")


def test_hybrid_preserves_historical_direct_and_bridges():
    from icml.sectoral.formality import BRIDGE
    from icml.seasonal.pipeline import reconcile_joint,audit_bridge
    periods=["2020-12","2021-01","2022-01","2023-01"]
    fine=[]; panel=[]; deps=[]
    sectors=sorted(BRIDGE)
    groups=sorted(set(BRIDGE.values()))
    for period in periods:
        deps.append({"period":period,"dep_code":"05","employed_sa":240.,"formal_sa":100.,"informal_sa":140.})
        for j,key in enumerate(sectors):
            v=float(j+1) if key!="NO_INFO" else 0.
            fine.append({"period":period,"dep_code":"05","sector_code":key,"employed_sector":v,"employed_sector_sa":v})
        for j,key in enumerate(groups):
            v=float(j+1)
            panel.append({"period":period,"dep_code":"05","sector_code":key,"employed":10.,
                          "informal":5.,"formal":5.,"formal_sa":v,"informal_sa":2*v})
    fine,panel,deps=map(pd.DataFrame,(fine,panel,deps))
    s0,p0=reconcile_joint(panel,fine,deps,"direct-v1")
    s,p=reconcile_joint(panel,fine,deps,"hybrid-v2")
    keys=["period","dep_code","sector_code"]
    early=["2020-12","2021-01"]
    for a,b,col in [(s,s0,"employed_sector_sa"),(p,p0,"formal_sa"),(p,p0,"informal_sa")]:
        a=a[a.period.isin(early)].set_index(keys).sort_index()
        b=b[b.period.isin(early)].set_index(keys).sort_index()
        np.testing.assert_array_equal(a[col],b[col])
    np.testing.assert_allclose(p.groupby("period").formal_sa.sum(),100)
    np.testing.assert_allclose(p.groupby("period").informal_sa.sum(),140)
    assert audit_bridge(s,p)<1e-7
    assert set(p.groupby("period").reconciliation_weight.first().tolist())=={0.,.5,1.}
    assert p.loc[p.sector_code.eq("SIN_MAPEO"),"employed_sa"].eq(0).all()
    assert s.loc[s.sector_code.eq("NO_INFO"),"employed_sector_sa"].eq(0).all()
    # A transfer between groups may preserve the department totals but break
    # fine-to-coarse accounting; it must be rejected.
    broken=p.copy()
    ix=broken.index[broken.period.eq("2023-01") & broken.sector_code.ne("SIN_MAPEO")][:2]
    broken.loc[ix[0],"employed_sa"]+=1
    broken.loc[ix[1],"employed_sa"]-=1
    with pytest.raises(ValueError,match="Fine-to-coarse"):
        audit_bridge(s,broken)


def test_profile_fallback_is_stable_and_frozen():
    from icml.seasonal.engine import seasonal_signal,refine_profile,adjust_series
    p=pd.period_range("2021-01",periods=69,freq="M")
    t=np.arange(len(p));y=(5000+10*t)*np.exp(.15*np.sin(2*np.pi*t/12))
    raw=seasonal_signal(y,p.month.to_numpy())
    record={"method":"none","reason":"score","raw_signal":raw,"train_start":"2021-01",
            "calibration_cutoff":"2026-09","candidates":{"none":{"remaining":raw,"revision":0.,"score":raw}}}
    refined=refine_profile(y,p,record,None)
    assert refined["method"]=="profile"
    assert refined["candidates"]["profile"]["accepted"] is True
    assert record["method"]=="none"  # never mutate the registry given as input
    result,refit,_=adjust_series(y,p,"2021-01",refined,(),None)
    assert refit==refined
    assert seasonal_signal(result,p.month.to_numpy())<raw*.3
    # A reversal of month effects is not stable seasonality.
    yy=(5000+10*t)*np.exp(np.where(t<len(t)//2,1,-1)*.15*np.sin(2*np.pi*t/12))
    bad=refine_profile(yy,p,record,None)
    assert bad["method"]=="none"


def test_pp_diagnostic_and_excel_roundtrip(tmp_path):
    from icml.seasonal.pipeline import percentage_point_signal
    from icml.seasonal.excel import write_table_xlsx,verify_table_xlsx
    from openpyxl import load_workbook
    dates=pd.period_range("2021-01",periods=69,freq="M")
    rate=.6+.01*np.sin(np.arange(69)*2*np.pi/12)
    assert percentage_point_signal(rate,dates.month.to_numpy())==pytest.approx(
        percentage_point_signal(1-rate,dates.month.to_numpy()))
    frame=pd.DataFrame({"dep_code":["05","11"],"period":["2026-08","2026-09"],
                        "employed_sa":[1234.25,567.],"rate_sa":[.5,np.nan]})
    out=tmp_path/"table.xlsx"
    write_table_xlsx(frame,out)
    verify_table_xlsx(out,2,frame.columns.tolist())
    wb=load_workbook(out,read_only=True,data_only=True)
    try:
        rows=list(wb["Seasonal"].iter_rows(min_col=1,max_col=4,values_only=True))
        assert rows[1]==("05","2026-08",1234.25,.5)
        assert rows[2]==("11","2026-09",567,None)
    finally:wb.close()
