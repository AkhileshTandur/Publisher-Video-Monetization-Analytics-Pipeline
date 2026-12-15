from datetime import datetime, timezone
import numpy as np
import pandas as pd
from app.pipeline import generate, aggregate, auction, forecast

def test_deterministic_generator_and_conservation():
    args=(datetime(2026,1,1,tzinfo=timezone.utc),1000,42,'test')
    one=generate(*args)
    assert one==generate(*args)
    assert len({e['_id'] for e in one})==1000
    result=aggregate(pd.DataFrame(one))
    assert result.requests.sum()==1000
    assert result.impressions.sum()==sum(e['impression'] for e in one)
    assert np.isclose(result.revenue.sum(),sum(e['revenue'] for e in one))

def test_second_price_auction_hand_calculated():
    f=pd.DataFrame({'eligible':[True,True,False],'highest_bid':[3.,1.5,5.],'second_bid':[2.,.5,4.]})
    r=auction(f,1)
    assert r['fill_rate']==2/3
    assert r['revenue']==.003
    assert r['ecpm']==1.5
    r=auction(f,2.5)
    assert r['fill_rate']==1/3
    assert r['revenue']==.0025

def test_raised_floor_never_increases_fill():
    f=pd.DataFrame(generate(datetime(2026,1,1,tzinfo=timezone.utc),1000,7,'test'))
    assert auction(f,2)['fill_rate']<=auction(f,1)['fill_rate']

def test_forecast_chronological_holdout():
    days=pd.date_range('2026-01-01',periods=60)
    frame=pd.DataFrame({'day':days.date,'requests':1000,'impressions':(800+10*np.sin(np.arange(60))).astype(int),'revenue':2.})
    result=forecast(frame)
    assert result['train_end']<result['test_start']
    assert len(result['predictions'])==14
    assert 0<=result['next_day_fill']<=1

def test_api_health_and_report():
    from app.server import app
    with app.test_client() as c:
        assert c.get('/api/health').status_code==200
        r=c.get('/api/report')
        assert r.status_code==200
        assert r.json['summary']['requests']>0
        assert c.get('/download/daily_metrics.csv').status_code==200
        assert c.get('/download/nope').status_code==404

def test_mongo_to_sql_replay_is_idempotent():
    from app.pipeline import mongo, pg, save_day
    dataset='demo-v1';day='2026-01-01'
    before=mongo().events.count_documents({'dataset':dataset,'day':day})
    assert before==3000
    assert save_day(dataset,day)==before
    assert save_day(dataset,day)==before
    with pg() as c:
        row=c.execute('SELECT sum(requests),sum(impressions),sum(revenue) FROM daily_metrics WHERE dataset=%s AND day=%s',(dataset,day)).fetchone()
    raw=list(mongo().events.find({'dataset':dataset,'day':day}))
    assert row[0]==before
    assert row[1]==sum(e['impression'] for e in raw)
    assert np.isclose(row[2],sum(e['revenue'] for e in raw))
