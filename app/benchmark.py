"""Single-day scale test independent of the forecasting history."""
import argparse
import json
import time
from datetime import datetime, timezone
from pymongo import ReplaceOne
from app.pipeline import generate, init_db, mongo, save_day, REPORTS

def benchmark(events, dataset):
    if events<1: raise ValueError('events must be positive')
    init_db()
    if mongo().events.find_one({'dataset':dataset}):
        raise ValueError('Choose an unused dataset name to measure fresh ingestion')
    start=time.perf_counter();day=datetime(2026,12,1,tzinfo=timezone.utc)
    for offset in range(0,events,10000):
        docs=generate(day,min(10000,events-offset),42+offset,dataset,offset)
        mongo().events.bulk_write([ReplaceOne({'_id':e['_id']},e,upsert=True) for e in docs],ordered=False)
        if offset%100000==0: print(f'{min(offset+10000,events):,}/{events:,} landed',flush=True)
    landed=time.perf_counter()
    transformed=save_day(dataset,'2026-12-01')
    end=time.perf_counter()
    assert transformed==events
    result={'dataset':dataset,'events':events,'ingestion_seconds':landed-start,'transformation_seconds':end-landed,
      'total_seconds':end-start,'events_per_second':events/(end-start),'environment':'local unless explicitly deployed elsewhere',
      'note':'Observed single-day batch duration; not proof of sustained daily AWS capacity or peak-memory bounds.'}
    REPORTS.mkdir(exist_ok=True)
    (REPORTS/'benchmark.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--events',type=int,default=100000);p.add_argument('--dataset',default='benchmark-v1');a=p.parse_args();benchmark(a.events,a.dataset)
