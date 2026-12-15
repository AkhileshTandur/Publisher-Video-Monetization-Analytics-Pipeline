"""Deterministic raw events -> MongoDB -> SQL marts -> honest holdout analysis."""
import argparse
import json
import os
import time
from functools import cache
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from pymongo import MongoClient, ReplaceOne
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / 'reports'
BASE_FLOOR = 1.0

@cache
def mongo():
    return MongoClient(os.getenv('MONGO_URI', 'mongodb://localhost:17017'), serverSelectionTimeoutMS=5000).publisher

def pg():
    return psycopg.connect(os.getenv('DATABASE_URL', 'postgresql://publisher:publisher_local_demo@localhost:15433/monetization'))

def init_db():
    mongo().events.create_index([('dataset', 1), ('day', 1)])
    with pg() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS daily_metrics (
          dataset TEXT, day DATE, device TEXT, format TEXT, ad_unit TEXT,
          requests BIGINT, impressions BIGINT, revenue DOUBLE PRECISION,
          timeouts BIGINT, no_bids BIGINT, below_floor BIGINT,
          PRIMARY KEY(dataset,day,device,format,ad_unit));
          CREATE TABLE IF NOT EXISTS pipeline_runs (
          dataset TEXT PRIMARY KEY, completed_at TIMESTAMPTZ, report JSONB);
          CREATE OR REPLACE VIEW monetization_metrics AS SELECT *,
          impressions::float / NULLIF(requests,0) AS fill_rate,
          revenue * 1000 / NULLIF(impressions,0) AS ecpm
          FROM daily_metrics''')

def generate(day, count, seed, dataset, offset=0):
    rng = np.random.default_rng(seed)
    device = rng.choice(['CTV', 'Mobile', 'Desktop'], count, p=[.45,.30,.25])
    fmt = np.where(device == 'CTV', 'video', rng.choice(['video','display'], count, p=[.4,.6]))
    units = np.where(fmt == 'video', rng.choice(['preroll','midroll'], count), 'banner')
    seasonal = .015 * np.sin(day.weekday() * 2*np.pi/7)
    timeout = rng.random(count) < np.where(device == 'CTV', .15+seasonal, .035)
    no_bid = (~timeout) & (rng.random(count) < .045)
    eligible = ~(timeout | no_bid)
    bid = rng.lognormal(np.where(fmt == 'video', 1.05, .35), .5)
    second = bid * rng.uniform(.45,.95,count)
    filled = eligible & (bid >= BASE_FLOOR)
    price = np.where(filled, np.maximum(BASE_FLOOR, second), 0)
    reasons = np.where(timeout,'timeout',np.where(no_bid,'no_bid',np.where(~filled,'below_floor','filled')))
    return [{'_id': f'{dataset}:{day:%Y%m%d}:{offset+i}', 'dataset':dataset,
      'day':day.strftime('%Y-%m-%d'), 'timestamp':day+timedelta(seconds=int(i*86400/count)),
      'device':str(device[i]),'format':str(fmt[i]),'ad_unit':str(units[i]),
      'eligible':bool(eligible[i]),'highest_bid':float(bid[i]),'second_bid':float(second[i]),
      'impression':int(filled[i]),'revenue':float(price[i]/1000),'reason':str(reasons[i])} for i in range(count)]

def aggregate(frame):
    if frame.empty:
        raise ValueError('No raw events available')
    for name, reason in [('timeouts','timeout'),('no_bids','no_bid'),('below_floor','below_floor')]:
        frame[name] = (frame.reason == reason).astype(int)
    result = frame.groupby(['day','device','format','ad_unit'],as_index=False).agg(
      requests=('_id','size'), impressions=('impression','sum'), revenue=('revenue','sum'),
      timeouts=('timeouts','sum'),no_bids=('no_bids','sum'),below_floor=('below_floor','sum'))
    assert (result.requests == result.impressions+result.timeouts+result.no_bids+result.below_floor).all()
    return result

def save_day(dataset, day):
    # Bounded ingestion + aggregate accumulation avoids materializing a 5M-event day.
    pieces=[]
    cursor=mongo().events.find({'dataset':dataset,'day':day}).batch_size(10000)
    batch=[]
    for event in cursor:
        batch.append(event)
        if len(batch)==10000:
            pieces.append(aggregate(pd.DataFrame(batch))); batch=[]
    if batch: pieces.append(aggregate(pd.DataFrame(batch)))
    if not pieces: raise ValueError('No events to transform')
    result=pd.concat(pieces).groupby(['day','device','format','ad_unit'],as_index=False).sum(numeric_only=True)
    with pg() as c:
        c.execute('DELETE FROM daily_metrics WHERE dataset=%s AND day=%s',(dataset,day))
        with c.cursor().copy('COPY daily_metrics (dataset,day,device,format,ad_unit,requests,impressions,revenue,timeouts,no_bids,below_floor) FROM STDIN') as cp:
            for row in result.itertuples(index=False,name=None): cp.write_row((dataset,)+row)
    return int(result.requests.sum())

def read_metrics(dataset):
    with pg() as c:
        cursor=c.execute('SELECT * FROM monetization_metrics WHERE dataset=%s ORDER BY day',(dataset,))
        return pd.DataFrame(cursor.fetchall(),columns=[x.name for x in cursor.description])

def forecast(metrics):
    daily=metrics.groupby('day',as_index=False)[['requests','impressions','revenue']].sum()
    daily['fill']=daily.impressions/daily.requests
    daily['dow']=pd.to_datetime(daily.day).dt.dayofweek
    for lag in [1,7]: daily[f'lag{lag}']=daily['fill'].shift(lag)
    daily['rolling7']=daily['fill'].shift(1).rolling(7).mean()
    clean=daily.dropna().copy()
    if len(clean)<28: raise ValueError('At least 35 days are needed for train/validation/test splits')
    features=['dow','lag1','lag7','rolling7']
    test=clean.iloc[-14:]; development=clean.iloc[:-14]
    validation=development.iloc[-7:]; train=development.iloc[:-7]
    candidates=[]
    for leaves in [3,7,15]:
        model=HistGradientBoostingRegressor(max_iter=100,max_leaf_nodes=leaves,min_samples_leaf=5,l2_regularization=1,random_state=42)
        model.fit(train[features],train['fill'])
        candidates.append((mean_absolute_error(validation['fill'],model.predict(validation[features])),leaves))
    leaves=min(candidates)[1]
    model=HistGradientBoostingRegressor(max_iter=100,max_leaf_nodes=leaves,min_samples_leaf=5,l2_regularization=1,random_state=42)
    model.fit(development[features],development['fill'])
    pred=np.clip(model.predict(test[features]),0,1)
    actual=test['fill'].to_numpy()
    mape=float(np.mean(np.abs((actual-pred)/actual))*100)
    baseline=float(np.mean(np.abs((actual-test.lag7.to_numpy())/actual))*100)
    last=daily.iloc[-1]
    next_features=pd.DataFrame([{'dow':(int(last.dow)+1)%7,'lag1':float(last['fill']), 'lag7':float(daily.iloc[-7]['fill']),'rolling7':float(daily['fill'].tail(7).mean())}])
    return {'mape_pct':mape,'baseline_mape_pct':baseline,'mae_percentage_points':float(mean_absolute_error(actual,pred)*100),
      'test_start':str(test.day.iloc[0]),'test_end':str(test.day.iloc[-1]),'train_end':str(development.day.iloc[-1]),
      'next_day_fill':float(np.clip(model.predict(next_features)[0],0,1)),
      'protocol':'One-day-ahead rolling evaluation: each test day uses only previously observed fill rates. Hyperparameters selected on earlier validation days.',
      'predictions':[{'day':str(d),'actual':float(a),'predicted':float(p)} for d,a,p in zip(test.day,actual,pred)]}

def auction(frame,floor):
    win=frame.eligible & (frame.highest_bid>=floor)
    impressions=int(win.sum()); revenue=float(np.maximum(frame.loc[win,'second_bid'],floor).sum()/1000)
    return {'floor':float(floor),'fill_rate':impressions/len(frame) if len(frame) else 0,'ecpm':revenue*1000/impressions if impressions else 0,'revenue':revenue,'requests':len(frame)}

def simulate(frame,cutoff):
    video=frame[frame['format']=='video']
    train=video[video.day<cutoff]; test=video[video.day>=cutoff]
    if train.empty or test.empty: raise ValueError('Both floor-selection and holdout events are required')
    floors=np.round(np.arange(.5,3.01,.1),2)
    base_train=auction(train,BASE_FLOOR)
    candidates=[auction(train,f) for f in floors]
    feasible=[r for r in candidates if 1-r['fill_rate']/base_train['fill_rate']<=.02]
    selected=max(feasible,key=lambda r:r['revenue'])['floor']
    baseline=auction(test,BASE_FLOOR); tuned=auction(test,selected)
    return {'selected_floor':selected,'baseline':baseline,'tuned':tuned,
      'ecpm_lift_pct':(tuned['ecpm']/baseline['ecpm']-1)*100,
      'relative_fill_loss_pct':(1-tuned['fill_rate']/baseline['fill_rate'])*100,
      'fill_loss_percentage_points':(baseline['fill_rate']-tuned['fill_rate'])*100,
      'revenue_lift_pct':(tuned['revenue']/baseline['revenue']-1)*100,
      'selection_curve':candidates,'holdout_curve':[auction(test,f) for f in floors],
      'assumption':'Synthetic second-price auction: payment=max(floor,second bid), only when highest bid clears floor. Fixed bids; no demand response. Floor selected on training days, evaluated on unseen days.'}

def analyze(dataset,elapsed,count):
    metrics=read_metrics(dataset); model=forecast(metrics)
    # Sample at most 2000 video events per day deterministically for bounded simulation.
    raw=[]
    for day in sorted(metrics.day.unique()):
        raw.extend(mongo().events.find({'dataset':dataset,'day':str(day),'format':'video'}).sort('_id',1).limit(2000))
    simulation=simulate(pd.DataFrame(raw),model['test_start'])
    segments=metrics.groupby(['device','format'],as_index=False)[['requests','impressions','revenue','timeouts','no_bids','below_floor']].sum()
    segments['fill_rate']=segments.impressions/segments.requests
    segments['ecpm']=segments.revenue*1000/segments.impressions
    total=metrics[['requests','impressions','revenue','timeouts','no_bids','below_floor']].sum()
    unfilled=int(total.requests-total.impressions)
    ctv_timeouts=int(metrics.loc[metrics.device=='CTV','timeouts'].sum())
    summary={'requests':int(total.requests),'impressions':int(total.impressions),'revenue':float(total.revenue),
      'fill_rate':float(total.impressions/total.requests),'ecpm':float(total.revenue*1000/total.impressions),
      'unfilled':unfilled,'ctv_timeout_share_unfilled_pct':ctv_timeouts/unfilled*100,
      'failures':{k:int(total[k]) for k in ['timeouts','no_bids','below_floor']}}
    daily=metrics.groupby('day',as_index=False)[['requests','impressions','revenue']].sum()
    daily['day']=daily.day.astype(str);daily['fill_rate']=daily.impressions/daily.requests
    report={'dataset':dataset,'created_at':datetime.now(timezone.utc).isoformat(),'synthetic':True,'summary':summary,
      'benchmark':{'events':count,'ingest_transform_seconds':elapsed,'events_per_second':count/elapsed,'environment':'local','aws_verified':False},
      'forecast':model,'simulation':simulation,'segments':segments.to_dict('records'),'daily':daily.to_dict('records')}
    REPORTS.mkdir(exist_ok=True)
    (REPORTS/'latest.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    metrics.to_csv(REPORTS/'daily_metrics.csv',index=False)
    text=f'''# Publisher monetization review — synthetic data

Processed {summary['requests']:,} requests. Fill rate: {summary['fill_rate']:.2%}; eCPM: ${summary['ecpm']:.2f}; simulated revenue: ${summary['revenue']:,.2f}.

CTV timeouts account for {summary['ctv_timeout_share_unfilled_pct']:.1f}% of unfilled requests. Review CTV partner latency and timeout settings before changing floors.

The gradient boosting model achieved {model['mape_pct']:.2f}% fill-rate MAPE on 14 held-out days, versus {model['baseline_mape_pct']:.2f}% for the seasonal baseline. Next-day estimated fill: {model['next_day_fill']:.2%}. This is a one-day-ahead evaluation, not a 14-day forecast issued all at once.

A ${simulation['selected_floor']:.2f} video floor selected on training data produced {simulation['ecpm_lift_pct']:.2f}% held-out eCPM lift, {simulation['relative_fill_loss_pct']:.2f}% relative fill loss ({simulation['fill_loss_percentage_points']:.2f} percentage points), and {simulation['revenue_lift_pct']:.2f}% revenue lift. The training constraint does not guarantee holdout compliance. These results assume fixed bids in a second-price auction and do not predict live market lift.

Measured local ingestion + transformation: {count:,} events in {elapsed:.1f}s. AWS throughput has not been measured. The resume's 5M/day, 8% MAPE, and 12% lift are targets, not pre-filled outcomes.
'''
    (REPORTS/'executive_summary.md').write_text(text,encoding='utf-8')
    with pg() as c:
        c.execute('INSERT INTO pipeline_runs VALUES (%s,now(),%s::jsonb) ON CONFLICT(dataset) DO UPDATE SET completed_at=excluded.completed_at,report=excluded.report',(dataset,json.dumps(report)))
    return report

def run(days=90,events_per_day=3000,seed=42,dataset='demo-v1'):
    if days<42 or events_per_day<100: raise ValueError('Use at least 42 days and 100 events/day')
    init_db(); start=time.perf_counter(); count=0
    origin=datetime(2026,1,1,tzinfo=timezone.utc)
    collection=mongo().events
    # A dataset name is immutable with respect to generation parameters.
    config={'days':days,'events_per_day':events_per_day,'seed':seed,'version':1}
    meta=mongo().datasets.find_one({'_id':dataset})
    if meta and meta['config']!=config: raise ValueError('Dataset already exists with different parameters; choose a new --dataset')
    mongo().datasets.update_one({'_id':dataset},{'$setOnInsert':{'config':config}},upsert=True)
    for d in range(days):
        day=origin+timedelta(days=d)
        for offset in range(0,events_per_day,10000):
            docs=generate(day,min(10000,events_per_day-offset),seed+d*100000+offset,dataset,offset)
            collection.bulk_write([ReplaceOne({'_id':e['_id']},e,upsert=True) for e in docs],ordered=False)
        count+=save_day(dataset,day.strftime('%Y-%m-%d'))
        if d%10==0 or d==days-1: print(f'Day {d+1}/{days}: {count:,} events landed and transformed',flush=True)
    report=analyze(dataset,time.perf_counter()-start,count)
    print(json.dumps({'summary':report['summary'],'mape_pct':report['forecast']['mape_pct'],'floor_lift_pct':report['simulation']['ecpm_lift_pct'],'benchmark':report['benchmark']},indent=2),flush=True)
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--days',type=int,default=90);parser.add_argument('--events-per-day',type=int,default=3000);parser.add_argument('--seed',type=int,default=42);parser.add_argument('--dataset',default='demo-v1');args=parser.parse_args()
    run(args.days,args.events_per_day,args.seed,args.dataset)
