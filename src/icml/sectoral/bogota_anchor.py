"""Reanchor Bogotá H16 using the monthly GEIH annex's rolling-quarter shares.

Monthly estimates are inferred jointly; the official rolling averages are not
monthly observations. The published city composition is a territorial proxy
for Bogotá D.C.; it is not an official department-month estimate.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
import json
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook

SECTORS = ("A","B","C","D_E","F","G","H","I","J","K","L","M_N","O_P_Q","R_S_T_U","NO_INFO")
# Source order matters: lodging (I) is BEFORE transportation (H).
SOURCE_ROWS = (
    ("NO_INFO","no informa"),
    ("A","agricultura"), ("B","explotacion de minas"), ("C","industrias manufactureras"),
    ("D_E","suministro de electricidad"), ("F","construccion"),
    ("G","comercio y reparacion"), ("I","alojamiento"), ("H","transporte"),
    ("J","informacion y comunicaciones"), ("K","actividades financieras"),
    ("L","actividades inmobiliarias"), ("M_N","actividades profesionales"),
    ("O_P_Q","administracion publica"), ("R_S_T_U","actividades artisticas"),
)
FIRST = "2025-01"
ANCHOR = "GEIH_BOGOTA_ROLLING_3M_COMPOSITION_CONSTRAINED_ESTIMATE"
POLICY = "BOGOTA_ROLLING_SHARE_V1"


def _norm(value):
    return "".join(c for c in unicodedata.normalize("NFKD",str(value).lower())
                   if not unicodedata.combining(c)).strip()


def read_windows(path: Path, cutoff: str) -> pd.DataFrame:
    """Read the Bogotá block by labels, verify the calendar and published totals."""
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb["Ocupados 23 Ciudades_rama_Trim"]
        rows = list(ws.values)
    finally:
        wb.close()
    hits = [i for i,r in enumerate(rows) if _norm(r[0]).replace(".","").strip()=="bogota dc"]
    if len(hits)!=1:
        raise ValueError("GEIH city branch sheet must have exactly one Bogotá D.C. block")
    start=hits[0]
    if _norm(rows[start+4][0])!="poblacion ocupada":
        raise ValueError("Bogotá employed label changed")
    for j,(_,prefix) in enumerate(SOURCE_ROWS):
        if not _norm(rows[start+5+j][0]).startswith(prefix):
            raise ValueError(f"Bogotá branch label changed: {rows[start+5+j][0]}")
    months = {v:i+1 for i,v in enumerate(("ene","feb","mar","abr","may","jun","jul","ago","sep","oct","nov","dic"))}
    year = None
    data=[]
    for c in range(1,len(rows[start+2])):
        header=rows[start+2][c]
        if header is None: continue
        y=rows[start+1][c]
        if isinstance(y,(int,float)) and 1900<=y<=2100: year=int(y)
        match=re.fullmatch(r"([a-z]{3})(?:\s+(\d{2,4}))?\s*[-–]\s*([a-z]{3})(?:\s+(\d{2,4}))?",_norm(header).rstrip("* ").strip())
        if not match or year is None or match[1] not in months or match[3] not in months:
            raise ValueError(f"Unrecognized rolling-quarter header: {header}")
        m1,m2=months[match[1]],months[match[3]]
        y2=int(match[4]) if match[4] else year
        y2=y2+2000 if y2<100 else y2
        end=pd.Period(year=y2,month=m2,freq="M")
        begin=end-2
        if begin.month!=m1:
            raise ValueError(f"Invalid rolling-quarter calendar: {header}")
        if match[2]:
            y1=int(match[2]); y1=y1+2000 if y1<100 else y1
            if begin.year!=y1: raise ValueError(f"Invalid rolling-quarter year: {header}")
        if str(end)<FIRST or str(end)>cutoff: continue
        total=float(rows[start+4][c])*1000
        vals={s:float(rows[start+5+j][c])*1000 for j,(s,_) in enumerate(SOURCE_ROWS)}
        v=np.array([vals[s] for s in SECTORS])
        if not np.isfinite(v).all() or (v<0).any() or not np.isfinite(total) or total<=0 or abs(v.sum()-total)>10:
            raise ValueError(f"Bogotá official branch totals do not close: {end}")
        data.append({"period":str(end),"official_total":total,**vals})
    d=pd.DataFrame(data).set_index("period")
    expected=list(pd.period_range(FIRST,cutoff,freq="M").astype(str))
    if list(d.index)!=expected:
        raise ValueError("Missing or duplicate Bogotá rolling-quarter observations")
    return d


def _project(z, upper):
    """Euclidean projection of rows onto a capped unit simplex."""
    if (upper.sum(axis=1)<1-1e-12).any(): raise ValueError("Infeasible Bogotá national capacity")
    low=(z-upper).min(axis=1); high=z.max(axis=1)
    for _ in range(48):
        mid=(low+high)/2
        too_high=np.clip(z-mid[:,None],0,upper).sum(axis=1)>1
        low=np.where(too_high,mid,low); high=np.where(too_high,high,mid)
    return np.clip(z-((low+high)/2)[:,None],0,upper)


def fit_monthly(target, weights, capacity, fixed, *, smoothness=0.04):
    """Solve a convex rolling-share fit, with smooth monthly changes and caps.

    fixed contains contributions from November/December 2024 when a window
    straddles the preserved historical vintage.
    """
    n=len(target)
    diff=np.diff(np.eye(n),axis=0)
    h=weights.T@weights + smoothness*(diff.T@diff)
    lipschitz=float(np.linalg.eigvalsh(h).max())
    rhs=weights.T@(target-fixed)
    x=_project(target,capacity)
    y=x.copy(); t=1.
    for i in range(3000):
        new=_project(y-(h@y-rhs)/lipschitz,capacity)
        if np.max(np.abs(new-x))<1e-11 and i>100:
            x=new; break
        t2=(1+np.sqrt(1+4*t*t))/2
        y=new+(t-1)/t2*(new-x); x=new; t=t2
    else:
        raise RuntimeError("Bogotá constrained monthly fit did not converge")
    if np.max(abs(x.sum(axis=1)-1))>1e-9: raise AssertionError("Bogotá monthly shares fail")
    return x


def _ras(seed, rows, cols):
    """Reconcile the remaining 32 territories, keeping Bogotá fixed."""
    rows=np.asarray(rows); cols=np.asarray(cols)
    if (cols<-1e-6).any() or abs(rows.sum()-cols.sum())>1e-5:
        raise ValueError("Incompatible remaining H16 national margins")
    cols=np.maximum(cols,0)
    x=np.where(cols[None,:]>0,np.maximum(seed,1e-12),0)
    for _ in range(2000):
        x*=np.divide(rows,x.sum(axis=1),out=np.zeros_like(rows),where=x.sum(axis=1)>0)[:,None]
        x*=np.divide(cols,x.sum(axis=0),out=np.zeros_like(cols),where=x.sum(axis=0)>0)[None,:]
        if max(abs(x.sum(axis=1)-rows).max(),abs(x.sum(axis=0)-cols).max())<1e-6:
            return x
    raise RuntimeError("Remaining territories did not reconcile")


def correct(dept_path, national_path, annex, cutoff, output, *, first=FIRST):
    """Write corrected core CSVs separately; do not touch input or reference bytes."""
    output=Path(output)
    if output.exists(): raise FileExistsError(output)
    d=pd.read_csv(dept_path,dtype=str,keep_default_na=False)
    n=pd.read_csv(national_path,dtype=str,keep_default_na=False)
    windows=read_windows(annex,cutoff).loc[first:]
    periods=windows.index.tolist()
    pre=[str(pd.Period(first,freq="M")-i) for i in (2,1)]
    active=pre+periods
    ids=sorted(d.dep_code.unique(),key=int)
    bog=next(i for i,c in enumerate(ids) if int(c)==11)
    if len(ids)!=33: raise ValueError("Expected 33 departments")
    index=pd.MultiIndex.from_product([active,ids,SECTORS],names=["period","dep_code","sector_code"])
    old=d.set_index(list(index.names)).loc[index]
    full=old.employed_full_sector.astype(float).to_numpy().reshape(len(active),33,15)
    rep=old.employed_represented_sector_proxy.astype(float).to_numpy().reshape(full.shape)
    totals=full.sum(axis=2); rep_totals=rep.sum(axis=2)
    nat=full.sum(axis=1)
    if not np.isfinite(full).all() or (full<0).any() or (totals[:,bog]<=0).any():
        raise ValueError("Invalid pre-anchor H16 panel")
    w=np.zeros((len(periods),len(active)))
    for i in range(len(periods)):
        w[i,i:i+3]=rep_totals[i:i+3,bog]/rep_totals[i:i+3,bog].sum()
    target=windows[list(SECTORS)].to_numpy()/windows[list(SECTORS)].sum(axis=1).to_numpy()[:,None]
    orig_shares=full[:,bog,:]/totals[:,bog,None]
    cap=np.minimum(1,nat[2:]/totals[2:,bog,None])
    fixed=w[:,:2]@orig_shares[:2]
    fitted=fit_monthly(target,w[:,2:],cap,fixed)
    result=full.copy()
    others=np.arange(len(ids))!=bog
    for i,b in enumerate(fitted,2):
        result[i,bog]=b*totals[i,bog]
        result[i,others]=_ras(full[i,others],totals[i,others],nat[i]-result[i,bog])
    shares=result/totals[:,:,None]
    represented=shares*rep_totals[:,:,None]
    maxrow=float(np.max(abs(result.sum(axis=2)-totals)))
    maxcol=float(np.max(abs(result.sum(axis=1)-nat)))
    maxrep=float(np.max(abs(represented.sum(axis=2)-rep_totals)))
    if max(maxrow,maxcol,maxrep)>1e-4 or (result<0).any():
        raise ValueError("Corrected panel violates original identities")
    before=w@orig_shares
    after=w@shares[:,bog,:]
    mae_before=float(np.mean(abs(before-target))*100)
    mae_after=float(np.mean(abs(after-target))*100)
    if not mae_after<mae_before:
        raise ValueError("Bogotá rolling anchor does not improve the original composition")
    # Keep all earlier rows text-identical, including their provenance.
    new=d.set_index(list(index.names))
    ix=index[2*33*15:]
    def fmt(a): return [format(float(v),".15g") for v in a.ravel()]
    for field,arr in (("sector_share",shares),("employed_full_sector",result),
                      ("employed_represented_sector_proxy",represented)):
        new.loc[ix,field]=fmt(arr[2:])
    bidx=pd.MultiIndex.from_product([periods,[ids[bog]],SECTORS],names=index.names)
    new.loc[bidx,"territorial_prior_status"]=POLICY
    new.loc[bidx,"annual_anchor_status"]=ANCHOR
    national=n.set_index(["period","sector_code"])
    ni=pd.MultiIndex.from_product([periods,SECTORS],names=national.index.names)
    nr=represented[2:].sum(axis=1)
    # Full national branch counts and shares are immutable; only proxy sums
    # change because the new territorial composition has different GEIH weights.
    national.loc[ni,"occupied_represented_department_proxy"]=fmt(nr)
    national.loc[ni,"share_represented_department_proxy"]=fmt(nr/nr.sum(axis=1)[:,None])
    output.mkdir(parents=True)
    new.reset_index().to_csv(output/"sectorial_departamental.csv",index=False,lineterminator="\n")
    national.reset_index().to_csv(output/"sectorial_nacional.csv",index=False,lineterminator="\n")
    diagnostic=pd.DataFrame({"period":np.repeat(periods,15),"sector_code":list(SECTORS)*len(periods),
        "official_rolling_share":target.ravel(),"before_rolling_share":before.ravel(),"after_rolling_share":after.ravel()})
    diagnostic.to_csv(output/"BOGOTA_WINDOWS_AUDIT.csv",index=False,lineterminator="\n")
    report = {"policy":POLICY,"first":first,"cutoff":cutoff,"source":Path(annex).name,
            "source_sha256":hashlib.sha256(Path(annex).read_bytes()).hexdigest(),
            "window_months":3,"official_geography":"Bogotá D.C. city",
            "monthly_values_are_estimates":True,"rolling_mae_pp_before":mae_before,
            "rolling_mae_pp_after":mae_after,"max_department_full_error":maxrow,
            "max_national_full_sector_error":maxcol,"max_department_geih_proxy_error":maxrep,
            "max_other_department_share_change_pp":float(np.max(abs(shares[2:,others]-full[2:,others]/totals[2:,others,None]))*100)}
    (output/"BOGOTA_ANCHOR_AUDIT.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    return report
