"""Real local GA execution, winner equivalence and cached continuation."""
import json
from pathlib import Path
from verify_bounded_search import api,wait,TARGET


def main():
    baseline=json.loads((TARGET/'api-verification.json').read_text(encoding='utf-8'))
    payload={**baseline['payload'],'search':dict(method='genetic',max_trials=200,time_limit_seconds=30,
                                                seed=42,population_size=20,mutation_rate=.2)}
    result,events=wait(api('/api/research/optimize',payload)['id'])
    assert result['search']['method']=='genetic'
    assert result['search']['algorithm']=='genetic-elitist-v1'
    assert result['combinations']==200
    assert result['search']['generations']>2
    assert len({r['id'] for r in result['rows']})==200
    assert result['search']['space_count']==96100
    repeated,_=wait(api('/api/research/open',{'id':result['id'],'row':result['best_id']})['id'])
    winner=next(r for r in result['rows'] if r['id']==result['best_id'])
    assert repeated['metrics']==winner['metrics']
    resumed,resume_events=wait(api('/api/research/optimize',{**payload,'resume_from':result['id'],
                                       'search':{**payload['search'],'max_trials':30}})['id'])
    assert resumed['search']['reused']==200 and resumed['combinations']==230
    assert resumed['rows'][:200]==result['rows']
    cancelled,cancel_events=wait(api('/api/research/optimize',{**payload,
                                   'search':{**payload['search'],'max_trials':10000}})['id'],stop_at=25)
    assert cancelled['search']['stop_reason']=='cancelled' and cancelled['combinations']>=25
    timed,timed_events=wait(api('/api/research/optimize',{**payload,
                               'search':{**payload['search'],'max_trials':10000,'time_limit_seconds':1}})['id'])
    assert timed['search']['stop_reason']=='time_limit' and timed['search']['elapsed_seconds']<2
    report=dict(payload=payload,id=result['id'],search=result['search'],valid_count=result['valid_count'],
                winner=winner,winner_metrics_equal=True,holdout=result['holdout_best'],
                resumed_id=resumed['id'],resumed_search=resumed['search'],
                cancelled_id=cancelled['id'],cancelled_search=cancelled['search'],
                deadline_id=timed['id'],deadline_search=timed['search'],events=events,
                resume_events=resume_events,cancel_events=cancel_events,timed_events=timed_events)
    (TARGET/'genetic-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('payload','winner','holdout','events','resume_events','cancel_events','timed_events')},ensure_ascii=True))


if __name__=='__main__':main()
