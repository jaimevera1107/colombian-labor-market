"""Forecast Lab v0.8.0 coherence methods for selected rate forecasts.

Forecast Lab fits point forecasts separately. The rate policies below close
economic identities for each territory and gate census bottom-up on historical
additivity. Nothing imposes national additivity on the GEIH universe.
"""

import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

KEY = ["universe", "product", "territory_id", "indicator"]

TD='unemployment_rate'; TO='employment_rate'; TGP='participation_rate'; TI='informality_rate'
LABOR=(TD,TO,TGP)
KEYS=KEY+['origin','target_period','horizon']
POLICIES=('direct','structural','reconciled')


def local_rates(x, policy):
    """Order TD, TO, TGP. Projection minimizes squared rate deviations.

    Profile out participation analytically conditional on unemployment, and
    minimize the one-dimensional objective (including both endpoints).
    """
    d,o,p=np.asarray(x,float)
    if not np.isfinite([d,o,p]).all() or not np.all((np.array([d,o,p])>=0)&(np.array([d,o,p])<=1)):
        raise ValueError('Invalid rates')
    if policy=='direct': return np.array([d,o,p])
    if policy=='structural': return np.array([d,p*(1-d),p])
    if policy!='reconciled': raise ValueError('Unknown policy')
    def prof(u):
        v=1-u; q=np.clip((p+v*o)/(1+v*v),0,1)
        return (u-d)**2+(q-p)**2+(q*v-o)**2,q
    # Multiple brackets and endpoints guard against a local minimum.
    grid=np.linspace(0,1,9); candidates=[(prof(u)[0],u) for u in grid]
    for a,b in zip(grid[:-1],grid[1:]):
        fit=minimize_scalar(lambda u:prof(u)[0],bounds=(a,b),method='bounded',options={'xatol':1e-11})
        if fit.success: candidates.append((fit.fun,fit.x))
    _,u=min(candidates); q=prof(u)[1]
    return np.array([u,q*(1-u),q])


def load_denominators(folder, manifest_hash):
    """Only census department denominators and additive membership; verify bytes."""
    folder=Path(folder).resolve(); raw=(folder/'MANIFEST.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=manifest_hash: raise ValueError('Delivery changed')
    m=json.loads(raw); tables={}
    for e in m['outputs']:
        product=e['source_product']
        if e['universe']!='census' or product not in ('labor.departamentos','labor.nacionales','informalidad.departamentos','informalidad.nacionales') or Path(e['path']).suffix.lower()!='.csv': continue
        path=(folder/e['path']).resolve()
        if not path.is_relative_to(folder): raise ValueError('Path outside delivery')
        b=path.read_bytes()
        if hashlib.sha256(b).hexdigest()!=e['sha256']: raise ValueError('Hash mismatch')
        if product in tables: raise ValueError('Duplicate product')
        f=pd.read_csv(io.BytesIO(b),dtype=str,keep_default_na=False)
        if len(f)!=e['rows'] or list(f.columns)!=e['columns'] or not f.universe.eq('census').all(): raise ValueError('Manifest mismatch')
        k='dep_code' if product.endswith('departamentos') else 'national_type'
        if f.duplicated([k,'period']).any(): raise ValueError('Duplicate denominator rows')
        f = f.drop(columns=['territory_id'], errors='ignore').rename(
            columns={k: 'territory_id'}
        )
        f["territory_id"] = f["territory_id"].astype(str).str.strip().map(lambda x: x.zfill(2) if x.isdigit() else x)
        if f.territory_id.eq('').any() or f.duplicated(['territory_id','period']).any(): raise ValueError('Invalid or duplicate normalized territory keys')
        f['period'] = pd.PeriodIndex(f.period, freq='M')
        for c in ('working_age','employed','unemployed','labor_force','informal'):
            if c in f: f[c]=pd.to_numeric(f[c].replace('',np.nan),errors='raise')
        tables[product]=f
    return tables


def weights_at(tables, origin, horizon, domain, lookback=12, tolerance=1e-5):
    """Historical census closure gate, using only observations <= origin.

    Return a complete membership/weight vector or refuse. Informality uses
    its own employed denominator, not the labor product's denominator.
    """
    stem='labor' if domain=='labor' else 'informalidad'
    dep=tables[stem+'.departamentos']; nat=tables[stem+'.nacionales']
    membership=tables['labor.departamentos']; origin=pd.Period(origin,freq='M')
    periods=pd.period_range(origin-lookback+1,origin,freq='M')
    mem=membership[membership.period.isin(periods)]
    if 'is_additive_member' not in mem: raise ValueError('Missing additive membership')
    flags=mem.is_additive_member.str.strip().str.lower()
    if not flags.isin(['true','false','1','0']).all(): raise ValueError('Unknown additive membership encoding')
    mem=mem[flags.isin(['true','1'])]; codes=sorted(mem.territory_id.unique())
    if len(codes)!=33 or len(mem)!=33*lookback or mem.groupby('period').territory_id.nunique().ne(33).any(): raise ValueError('Incomplete 33-member census history')
    d=dep[dep.period.isin(periods)&dep.territory_id.isin(codes)]
    n=nat[nat.period.isin(periods)&nat.territory_id.eq('ICML_COMPLETO')].set_index('period')
    columns=['working_age','employed','unemployed','labor_force'] if domain=='labor' else ['employed','informal']
    if not set(columns).issubset(d) or not set(columns).issubset(n): raise ValueError('Missing closure quantities')
    if len(d)!=33*lookback or len(n)!=lookback or not np.isfinite(d[columns]).all().all() or not np.isfinite(n[columns]).all().all(): raise ValueError('Incomplete closure history')
    if (d[columns]<0).any().any() or (n[columns]<0).any().any(): raise ValueError('Negative quantities')
    for frame in (d,n):
        if domain=='labor':
            if not np.allclose(frame.employed+frame.unemployed,frame.labor_force,rtol=tolerance,atol=1e-6) or (frame.labor_force>frame.working_age*(1+tolerance)).any(): raise ValueError('Historical economic identity failed')
        elif (frame.informal>frame.employed*(1+tolerance)).any(): raise ValueError('Historical informality identity failed')
    if not np.allclose(d.groupby('period')[columns].sum().reindex(periods),n[columns].reindex(periods),rtol=tolerance,atol=1e-6): raise ValueError('Historical territorial closure failed')
    # Repeat the most recent observed seasonal cycle for any horizon.
    ref=origin-11+(int(horizon)-1)%12
    den='working_age' if domain=='labor' else 'employed'
    w=d[d.period.eq(ref)].set_index('territory_id')[den].reindex(codes)
    if not np.isfinite(w).all() or (w<=0).any(): raise ValueError('Invalid denominator forecast')
    return w.astype(float)


def transform(points, tables=None, *, _weight_cache=None):
    """Return comparable policies; incomplete labor triples are explicitly skipped.

    Census aggregation is bottom-up after local transformation. GEIH remains
    locally coherent without asserting additivity. No silent fallback.
    """
    if points.duplicated(KEYS).any(): raise ValueError('Duplicate input points')
    rows=[]; failures=[]
    weight_cache = {} if _weight_cache is None else _weight_cache
    for (origin,target,h,u), g in points.groupby(['origin','target_period','horizon','universe'],sort=True):
        for policy in POLICIES:
            out=[]
            for (product,territory), s in g.groupby(['product','territory_id']):
                z=s.set_index('indicator'); labor=product.startswith('labor.')
                if labor and not set(LABOR).issubset(z.index):
                    failures.append(dict(origin=origin,horizon=h,universe=u,product=product,territory_id=territory,policy=policy,reason='Incomplete labor triple')); continue
                names=LABOR if labor else (TI,)
                if not set(names).issubset(z.index): continue
                try:
                    vals=local_rates(z.loc[list(names),'forecast'],policy) if labor else z.loc[list(names),'forecast'].to_numpy(float)
                    if not np.isfinite(vals).all() or np.any((vals<0)|(vals>1)): raise ValueError('Invalid rates')
                except ValueError as exc:
                    failures.append(dict(origin=origin,horizon=h,universe=u,product=product,territory_id=territory,policy=policy,reason=str(exc))); continue
                for indicator,value in zip(names,vals):
                    r=z.loc[indicator].to_dict(); r['source_forecast']=r['forecast']; r.update(indicator=indicator,forecast=float(value),policy=policy,coherence_status='DIRECT' if policy=='direct' else 'LOCAL_COHERENT'); out.append(r)
            # Restore grouping keys omitted by set_index (all others retained).
            f=pd.DataFrame(out)
            if f.empty: continue
            f['numerator']=np.nan; f['denominator']=np.nan
            if policy!='direct' and u=='census' and tables is not None:
                for domain, stem, names in [('labor','labor',LABOR),('informality','informalidad',(TI,))]:
                    try:
                        cache_key=(str(origin),int(h),domain)
                        if cache_key not in weight_cache:
                            try:
                                weight_cache[cache_key]=weights_at(tables,origin,h,domain)
                            except (ValueError,KeyError) as exc:
                                weight_cache[cache_key]=exc
                        w=weight_cache[cache_key]
                        if isinstance(w,Exception): raise w
                        dep=f[f['product'].eq(stem+'.departamentos')].pivot(index='territory_id',columns='indicator',values='forecast').reindex(w.index)
                        if not set(names).issubset(dep.columns) or not np.isfinite(dep[list(names)]).all().all(): raise ValueError('Incomplete departmental forecasts')
                        if domain=='labor':
                            fl=w*dep[TGP]; emp=w*dep[TO]; unemp=fl*dep[TD]
                            if fl.sum()<=0: raise ValueError('Zero labor force')
                            values={TD:unemp.sum()/fl.sum(),TO:emp.sum()/w.sum(),TGP:fl.sum()/w.sum()}
                            parts={TD:(unemp,fl),TO:(emp,w),TGP:(fl,w)}
                        else:
                            values={TI:float((w*dep[TI]).sum()/w.sum())}
                            parts={TI:(w*dep[TI],w)}
                        mask=f['product'].eq(stem+'.nacionales')&f.territory_id.eq('ICML_COMPLETO')
                        if set(f.loc[mask,'indicator'])!=set(names): raise ValueError('Missing comparable national forecast')
                        f.loc[mask,'forecast']=f.loc[mask,'indicator'].map(values)
                        f.loc[mask,'coherence_status']='CENSUS_BOTTOM_UP'
                        for indicator,(num,den) in parts.items():
                            dm=f['product'].eq(stem+'.departamentos')&f.indicator.eq(indicator)&f.territory_id.isin(w.index)
                            nm=mask&f.indicator.eq(indicator)
                            f.loc[dm,'numerator']=f.loc[dm,'territory_id'].map(num)
                            f.loc[dm,'denominator']=f.loc[dm,'territory_id'].map(den)
                            f.loc[nm,'numerator']=num.sum(); f.loc[nm,'denominator']=den.sum()
                            f.loc[dm,'coherence_status']='CENSUS_MEMBER_COHERENT'
                    except (ValueError,KeyError) as exc:
                        failures.append(dict(origin=origin,horizon=h,universe=u,product=stem+'.nacionales',territory_id='ICML_COMPLETO',policy=policy,reason=str(exc)))
                        # Retain locally coherent estimate, explicitly mark territorial failure.
                        mask=f['product'].eq(stem+'.nacionales')
                        f.loc[mask,'coherence_status']='TERRITORIAL_GATE_FAILED'
            # Original scale metrics belong to the base forecasts, not the transformed policy.
            f=f.drop(columns=['error_pp','scaled_abs','scaled_sq'],errors='ignore')
            if 'actual' in f: f['error_pp']=100*(f.forecast-f.actual)
            rows.append(f)
    return (pd.concat(rows,ignore_index=True) if rows else pd.DataFrame(),pd.DataFrame(failures))
