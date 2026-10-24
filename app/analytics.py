"""Display aggregation, conditional accounting, and descriptive volatility."""
import math
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal as D
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def aggregate(bars, seconds):
    if not bars:
        return []
    base = bars[0]['seconds']
    if seconds < base or seconds % base or any(b['seconds'] != base for b in bars):
        raise ValueError('Период графика не может быть мельче или несовместим с исходными свечами')
    buckets = {}
    for b in bars:
        t = b['t']//seconds*seconds
        if t not in buckets:
            buckets[t] = dict(t=t,open=b['open'],high=b['high'],low=b['low'],close=b['close'],volume=b['volume'],seconds=seconds,count=1)
        else:
            x = buckets[t]
            x.update(high=max(x['high'],b['high']),low=min(x['low'],b['low']),close=b['close'],volume=x['volume']+b['volume'],count=x['count']+1)
    return [{**b,'complete':b['count']==seconds//base} for b in buckets.values()]


DISPLAY_INTERVALS = (1, 60, 300, 900, 1800, 3600, 14400, 86400, 604800)


def chart_candles(bars, requested_seconds, max_points=7000):
    """Keep the full visible span; use a coarser overview only when needed."""
    if not bars:
        return [], requested_seconds
    if max_points < 1:
        raise ValueError('Лимит свечей графика должен быть положительным')
    base = bars[0]['seconds']
    needed_seconds = max(requested_seconds, math.ceil(len(bars) * base / max_points))
    choices = [s for s in DISPLAY_INTERVALS if s >= needed_seconds and s % requested_seconds == 0]
    display_seconds = choices[0] if choices else math.ceil(needed_seconds / requested_seconds) * requested_seconds
    display = aggregate(bars, display_seconds)
    while len(display) > max_points:
        display_seconds *= 2
        display = aggregate(bars, display_seconds)
    return display, display_seconds


def chart_window(start, end, window_start=None, window_end=None):
    if (window_start is None) != (window_end is None):
        raise ValueError('Укажите обе границы видимого окна графика')
    if window_start is None:
        return start, end
    left, right = max(start, window_start), min(end, window_end)
    if not start <= left < right <= end:
        raise ValueError('Видимое окно графика вне выбранного периода')
    return left, right


def equity(bars, orders, initial, fee, bot_start):
    cash, base, rate = D(str(initial)), D(0), D(str(fee))
    if not D(0) <= rate < D('.05'):
        raise ValueError('Комиссия вне допустимого диапазона')
    fills = sorted(orders,key=lambda x:x['t'])
    index, points, peak = 0, [], D(str(initial))
    for b in bars:
        close_time = b['t']+b['seconds']
        if close_time <= bot_start:
            continue
        while index < len(fills) and fills[index]['t'] < close_time:
            f = fills[index]
            qty, price = D(str(f['quantity'])), D(str(f['price']))
            if f['side']=='BUY':
                base += qty*(1-rate)
                cash -= qty*price
            else:
                base -= qty
                cash += qty*price*(1-rate)
            index += 1
        value = cash+base*D(str(b['close']))
        peak = max(peak,value)
        points.append(dict(t=close_time,value=float(value),cash=float(cash),base=float(base),fills_seen=index,
                           drawdown=float(value/peak-1)*100,negative_balance=cash<0 or base<0))
    return points


def volatility(bars, tz='UTC'):
    try:
        zone = timezone.utc if tz=='UTC' else ZoneInfo(tz)
    except ZoneInfoNotFoundError as exc:
        raise ValueError('Нет базы часовых поясов. Выберите UTC или установите tzdata.') from exc
    if bars and any(b['seconds'] != 60 for b in bars):
        raise ValueError('Анализ волатильности использует фиксированный шаг 1 минута')
    hourly, daily = defaultdict(list), defaultdict(list)
    returns, gaps, ss = [], 0, 0.0
    for previous,current in zip(bars,bars[1:]):
        if current['t']-previous['t'] != 60 or not current.get('complete',True) or not previous.get('complete',True):
            gaps += 1
            continue
        r = math.log(current['close']/previous['close'])
        # A return ending exactly at 01:00 belongs to the 00:00–01:00 hour.
        # Bucket by the minute's opening timestamp; DST stays explicit.
        end = current['t']+60
        hourly[current['t']//3600*3600].append(r)
        daily[current['t']//86400*86400].append(r)
        returns.append((end,r))
        ss += r*r
    hours = []
    for t, rs in sorted(hourly.items()):
        local = datetime.fromtimestamp(t,zone)
        hours.append(dict(t=t,rv=math.sqrt(sum(r*r for r in rs))*100,count=len(rs),coverage=len(rs)/60,
                          weekday=local.weekday(),hour=local.hour,date=local.date().isoformat()))
    days, history = [], []
    for t, rs in sorted(daily.items()):
        stamp = datetime.fromtimestamp(t,timezone.utc)
        rv = math.sqrt(sum(r*r for r in rs))*100
        full = len(rs)==1440
        thresholds = sorted(history[-90:])
        regime = 'Недостаточно истории'
        if full and len(thresholds)>=30:
            low,high = thresholds[int((len(thresholds)-1)*.25)],thresholds[int((len(thresholds)-1)*.75)]
            regime = 'Высокая' if rv>high else 'Низкая' if rv<low else 'Обычная'
        days.append(dict(t=t,rv=rv,count=len(rs),coverage=len(rs)/1440,complete=full,regime=regime,
                         weekday=stamp.weekday(),month=stamp.month,year=stamp.year,season=(stamp.month%12)//3))
        if full:
            history.append(rv)
    def group(values,key):
        buckets=defaultdict(list)
        for x in values:
            buckets[x[key]].append(x['rv'])
        return [dict(key=k,mean=statistics.mean(v),median=statistics.median(v),n=len(v)) for k,v in sorted(buckets.items())]
    complete_days=[d for d in days if d['complete']]
    complete_hours=[h for h in hours if h['count']==60]
    cells=defaultdict(list)
    for h in complete_hours:
        cells[(h['weekday'],h['hour'])].append(h['rv'])
    heatmap=[dict(day=k[0],hour=k[1],rv=statistics.mean(v),n=len(v)) for k,v in sorted(cells.items())]
    span = bars[-1]['t']-bars[0]['t'] if len(bars)>1 else 0
    warnings=[]
    if span<730*86400:
        warnings.append('Меньше двух лет: годовую сезонность нельзя считать устойчивой.')
    if gaps:
        warnings.append(f'Пропуски разорвали {gaps} последовательностей; доходности через разрывы исключены.')
    if any(not d['complete'] for d in days):
        warnings.append('Неполные дни исключены из сезонных средних; дневные метрики сгруппированы в UTC.')
    if not complete_days:
        warnings.append('Нет полных дней для сезонных средних.')
    return dict(base_seconds=60,timezone=tz,valid_returns=len(returns),gap_count=gaps,sum_squared_returns=ss,
                days=days,hours=hours,by_hour=group(complete_hours,'hour'),by_weekday=group(complete_days,'weekday'),
                by_month=group(complete_days,'month'),by_season=group(complete_days,'season'),heatmap=heatmap,
                years=sorted({d['year'] for d in complete_days}),complete_days=len(complete_days),
                seasonality_supported=False,coverage_warnings=warnings,
                inference='Описательная статистика. Устойчивость и прогнозная сила не проверены вне выборки.')
