"""Spot-grid-specific, reproducible summary metrics for frozen reports."""
import math


def _drawdown(values):
    peak=None;maximum=0.;relative=0.
    for value in values:
        peak=value if peak is None else max(peak,value)
        drop=max(0.,peak-value)
        maximum=max(maximum,drop)
        if peak>0:relative=max(relative,drop/peak*100)
    return maximum,relative


def _streaks(values):
    current_win=current_loss=max_win=max_loss=0;win_lengths=[];loss_lengths=[]
    for value in values:
        if value>0:
            if current_loss:loss_lengths.append(current_loss)
            current_win+=1;current_loss=0
        elif value<0:
            if current_win:win_lengths.append(current_win)
            current_loss+=1;current_win=0
        else:
            if current_win:win_lengths.append(current_win)
            if current_loss:loss_lengths.append(current_loss)
            current_win=current_loss=0
        max_win=max(max_win,current_win);max_loss=max(max_loss,current_loss)
    if current_win:win_lengths.append(current_win)
    if current_loss:loss_lengths.append(current_loss)
    return max_win,max_loss,(sum(win_lengths)/len(win_lengths) if win_lengths else None),(sum(loss_lengths)/len(loss_lengths) if loss_lengths else None)


def _cycles(trades):
    groups={}
    for trade in trades:
        cid=trade.get('cycle_id')
        if trade.get('kind')=='grid' and not cid:return None
        if cid:groups.setdefault(str(cid),[]).append(trade)
    completed=[]
    for cid,items in groups.items():
        buys=[t for t in items if t.get('side')=='BUY'];sells=[t for t in items if t.get('side')=='SELL']
        if not sells and len(buys)==1:continue
        if len(buys)!=1 or len(sells)!=1 or sells[0].get('cycle_pnl') is None:return None
        profit=float(sells[0]['cycle_pnl'])
        completed.append(dict(id=cid,profit=profit,holding_seconds=max(0,int(sells[0]['t'])-int(buys[0]['t']))))
    return completed


def calculate(run,bars,statement_rows):
    config=run['config'];metrics=run['metrics'];step=int(run.get('base_seconds',config.get('base_seconds',0)))
    start=int(run.get('start',0));end=int(run.get('end',0))
    expected=(end-start)//step if step>0 and end>start and (end-start)%step==0 else None
    observed=0;last_seen=None
    if expected is not None:
        for bar in bars:
            t=int(bar['t'])
            if start<=t<end and (t-start)%step==0 and t!=last_seen:observed+=1
            last_seen=t
    coverage=100*observed/expected if expected else None
    missing=expected-observed if expected is not None else None
    cycles=_cycles(run.get('trades',[]));profits=[c['profit'] for c in cycles] if cycles is not None else []
    wins=[v for v in profits if v>0];losses=[v for v in profits if v<0]
    gross_profit=sum(wins) if cycles is not None else None;gross_loss=sum(losses) if cycles is not None else None
    factor=(gross_profit/abs(gross_loss) if gross_loss else ('∞' if gross_profit else None)) if cycles is not None else None
    equity_values=[float(p['value']) for p in run.get('equity',[]) if math.isfinite(float(p['value']))]
    equity_dd_close,equity_dd_pct_close=_drawdown(equity_values)
    equity_dd=float(metrics.get('max_drawdown_abs',equity_dd_close))
    equity_dd_pct=float(metrics.get('max_drawdown_pct',equity_dd_pct_close))
    balance_values=[float(config['investment'])]
    for row in statement_rows:
        if row.get('row_type')=='fill':
            balance_values.append(float(row.get('balance') if row.get('balance') is not None else balance_values[-1]))
    balance_dd,balance_dd_pct=_drawdown(balance_values)
    returns=[]
    points=run.get('equity',[])
    for previous,current_point in zip(points,points[1:]):
        previous_value=float(previous['value']);current_value=float(current_point['value'])
        if previous_value>0:returns.append(current_value/previous_value-1)
    if step>0 and len(returns)>=30:
        mean=sum(returns)/len(returns)
        variance=sum((value-mean)**2 for value in returns)/(len(returns)-1)
        sharpe=(mean/math.sqrt(variance)*math.sqrt(365.25*86400/step)) if variance>0 else None
    else:sharpe=None
    max_win=max_loss=avg_win_streak=avg_loss_streak=None
    if cycles is not None:max_win,max_loss,avg_win_streak,avg_loss_streak=_streaks(profits)
    durations=[c['holding_seconds'] for c in cycles] if cycles is not None else []
    cycle_count=len(profits) if cycles is not None else None
    raw=dict(coverage_pct=coverage,expected_bars=expected,observed_bars=observed,missing_bars=missing,
             bars=len(bars),symbol=config['symbol'],net_profit=float(metrics['total_pnl']),
             gross_profit=gross_profit,gross_loss=gross_loss,profit_factor=factor,
             balance_max_drawdown=balance_dd,balance_max_drawdown_pct=balance_dd_pct,
             equity_max_drawdown=equity_dd,equity_max_drawdown_pct=equity_dd_pct,
             recovery_factor=(float(metrics['total_pnl'])/equity_dd if equity_dd else None),sharpe=sharpe,
             completed_cycles=cycle_count,winning_cycles=len(wins) if cycles is not None else None,
             losing_cycles=len(losses) if cycles is not None else None,
             win_rate_pct=(len(wins)/cycle_count*100 if cycle_count else None),
             expectancy=(sum(profits)/cycle_count if cycle_count else None),best_cycle=max(profits) if profits else None,
             worst_cycle=min(profits) if profits else None,average_winning_cycle=sum(wins)/len(wins) if wins else None,
             average_losing_cycle=sum(losses)/len(losses) if losses else None,
             max_win_streak=max_win,max_loss_streak=max_loss,average_win_streak=avg_win_streak,
             average_loss_streak=avg_loss_streak,min_holding_seconds=min(durations) if durations else None,
             max_holding_seconds=max(durations) if durations else None,
             average_holding_seconds=sum(durations)/len(durations) if durations else None,
             ticks=None,margin_level=None,swap=None,mfe_mae=None)
    groups=[
        ('Результаты',[('Качество истории','coverage_pct','%'),('Пропущено свечей','missing_bars','шт.'),('Бары','bars','шт.'),('Символ','symbol',''),('Чистая прибыль','net_profit',config['quote_asset']),('Общая прибыль','gross_profit',config['quote_asset']),('Общий убыток','gross_loss',config['quote_asset']),('Фактор прибыли','profit_factor','')]),
        ('Просадка и риск',[('Абсолютное снижение quote cash','balance_max_drawdown',config['quote_asset']),('Максимальное снижение quote cash','balance_max_drawdown_pct','%'),('Абсолютная просадка equity','equity_max_drawdown',config['quote_asset']),('Максимальная просадка equity','equity_max_drawdown_pct','%'),('Фактор восстановления','recovery_factor',''),('Коэффициент Шарпа (годовой, свечной)','sharpe','')]),
        ('Статистика циклов',[('Всего закрытых циклов','completed_cycles','шт.'),('Прибыльные циклы','winning_cycles','шт.'),('Убыточные циклы','losing_cycles','шт.'),('Доля прибыльных циклов','win_rate_pct','%'),('Матожидание цикла','expectancy',config['quote_asset']),('Лучший цикл','best_cycle',config['quote_asset']),('Худший цикл','worst_cycle',config['quote_asset']),('Средний прибыльный цикл','average_winning_cycle',config['quote_asset']),('Средний убыточный цикл','average_losing_cycle',config['quote_asset']),('Макс. серия выигрышей','max_win_streak','шт.'),('Средняя серия выигрышей','average_win_streak','шт.'),('Макс. серия проигрышей','max_loss_streak','шт.'),('Средняя серия проигрышей','average_loss_streak','шт.')]),
        ('Время удержания цикла',[('Минимальное время удержания','min_holding_seconds',''),('Среднее время удержания','average_holding_seconds',''),('Максимальное время удержания','max_holding_seconds','')])]
    sections=[dict(title=title,metrics=[dict(label=label,key=key,unit=unit,value=raw[key]) for label,key,unit in rows]) for title,rows in groups]
    notes=[
        'Полнота истории проверяется только по непрерывности свечей; качество тиковых данных здесь неизвестно.',
        'Просадка equity учитывает внутрисвечной путь там, где он сохранён симуляцией; старые расчёты могут содержать только закрытия свечей. Время циклов ограничено точностью свечи.',
        'Просадка quote cash может отражать покупку базового актива, а не реализованный убыток; equity учитывает оба актива.',
        'Коэффициент Шарпа годовой и рассчитан по доходностям исходных свечей; при менее чем 30 доходностях не показывается.',
        'В статистике трейд означает закрытый grid-цикл; незакрытый цикл не входит в прибыльные/убыточные.',
        'Spot-модель не использует маржу и swap; OHLC не содержит тики или внутрисделочные MFE/MAE. Эти MT5-метрики неприменимы или недоступны.'
    ]
    if cycles is None:notes.append('Статистика циклов не рассчитана: у некоторых исполнений нет однозначной связи BUY/SELL.')
    return dict(raw=raw,sections=sections,notes=notes)
