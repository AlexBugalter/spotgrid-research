"""Frozen, reproducible report for a pair of sequential zone policies."""
import csv
import html
import math
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import reporting, simulation


def create(research, rid, payload, source, cancel, progress):
    root = reporting.root(research)
    root.mkdir(parents=True, exist_ok=True)
    final = reporting.folder(research, rid)
    if final.exists():
        raise ValueError('Отчёт с этим ID уже существует')
    progress('Готовлю общий отчёт, сделки и кривые капитала двух способов перехода…')
    meta = dict(id=rid, title=payload['title'], created_at=datetime.now(timezone.utc).isoformat(),
                source_id=source['id'], source_kind='zones', venue=source['settings']['venue'],
                symbol=source['settings']['symbol'], start=source['start'], end=source['end'],
                report_url=f'/reports/{rid}/index.html', json_url=f'/reports/{rid}/run.json',
                csv_url=f'/reports/{rid}/trades.csv', summary_url=f'/reports/{rid}/summary.csv')
    if not source.get('activity'):
        # Backfill older saved zone runs from the original candle store.
        step = source['manifest']['base_seconds']
        bars = research.store.load(source['settings']['venue'], source['settings']['symbol'],
                                   source['start'], source['end'], step, max_rows=None)
        active_seconds = sum(z['end'] - z['start'] for z in source['zones'])
        outside_seconds = 0
        zone_index = 0
        for bar in bars:
            while zone_index < len(source['zones']) and bar['t'] >= source['zones'][zone_index]['end']:
                zone_index += 1
            if zone_index == len(source['zones']):
                break
            zone = source['zones'][zone_index]
            if zone['start'] <= bar['t'] < zone['end'] and (bar['close'] < zone['lower'] or bar['close'] > zone['upper']):
                outside_seconds += step
        source['activity'] = dict(active_days=active_seconds / 86400,
                                  outside_days=outside_seconds / 86400,
                                  outside_definition='Свечи внутри выбранных зон, закрывшиеся за ценовыми границами.')
    display = {k:v for k,v in source.items() if k != 'policies'}
    display['policies'] = {}
    for name, outcome in source['policies'].items():
        points = outcome['equity']
        stride = max(1, math.ceil(len(points)/4000))
        display['policies'][name] = {**outcome,
            'equity': points[::stride] + ([points[-1]] if points and (len(points)-1)%stride else []),
            'trades': outcome['trades'][:300], 'trades_total': len(outcome['trades'])}
    template = (Path(__file__).parent/'static'/'zone_report.html').read_text(encoding='utf-8')
    static = Path(__file__).parent/'static'
    path = Path(tempfile.mkdtemp(prefix='.zone-report-', dir=root))
    try:
        research.write(path/'meta.json', meta)
        research.write(path/'data.json', display)
        research.write(path/'run.json', source)
        with (path/'trades.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            fields = ['policy','zone','t','phase','side','quantity','price','kind','fee_amount','fee_asset','fee_quote']
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
            writer.writeheader()
            for outcome in source['policies'].values():
                for trade in outcome['trades']:
                    if cancel():raise simulation.Cancelled('Создание отчёта отменено')
                    writer.writerow(trade)
        with (path/'summary.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['policy','zone','start_utc','end_utc','lower','upper','intervals',
                             'opening_equity','gap_pnl','stage_pnl','fees_quote',
                             'transition_cost_quote','final_equity','base_remaining'])
            for name, outcome in source['policies'].items():
                for stage in outcome['stages']:
                    b = stage['bounds']
                    writer.writerow([name,stage['zone'],b['start'],b['end'],b['lower'],b['upper'],b['intervals'],
                        stage['opening_equity'],stage['gap_pnl'],stage['pnl'],stage['fees_quote'],
                        stage['transition_cost_quote'],stage['final_equity'],stage['base']])
        for name in ('zone_report.js','zone_report.css'):
            shutil.copyfile(static/name, path/name)
        shutil.copyfile(static/'vendor'/'plotly-3.1.0.min.js',path/'plotly.min.js')
        shutil.copyfile(static/'vendor'/'LICENSE-Plotly.txt',path/'LICENSE-Plotly.txt')
        (path/'index.html').write_text(template.replace('__TITLE__',html.escape(payload['title'])),encoding='utf-8')
        if cancel():raise simulation.Cancelled('Создание отчёта отменено')
        path.rename(final)
    finally:
        if path.exists():shutil.rmtree(path)
    return meta
