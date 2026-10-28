"""Sequential chart zones evaluated with two explicit spot handoff policies."""
import math

from . import experiments, market, simulation

MAX_ZONES = 24


def _zones(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ZONES:
        raise ValueError(f'Укажите от 1 до {MAX_ZONES} торговых зон')
    result = []
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f'Зона {index}: нужны границы и число сеток')
        start, end = market.timestamp(item['start']), market.timestamp(item['end'])
        if end <= start:
            raise ValueError(f'Зона {index}: конец должен быть позже начала')
        lower = simulation.number(item['lower'], f'Зона {index}: нижняя цена', 1e-12)
        upper = simulation.number(item['upper'], f'Зона {index}: верхняя цена', 1e-12)
        if upper <= lower:
            raise ValueError(f'Зона {index}: верхняя цена должна быть выше нижней')
        count = simulation.number(item['intervals'], f'Зона {index}: число сеток', 2, 500)
        if count != int(count):
            raise ValueError(f'Зона {index}: число сеток должно быть целым')
        result.append(dict(start=start, end=end, lower=lower, upper=upper, intervals=int(count)))
    result.sort(key=lambda item: (item['start'], item['end']))
    if any(a['end'] > b['start'] for a, b in zip(result, result[1:])):
        raise ValueError('Торговые зоны не должны пересекаться по времени')
    return result


def _transition_cost(trade, mark):
    quantity = trade['quantity']
    if trade['side'] == 'BUY':
        spread = quantity * (trade['price'] - mark)
    else:
        spread = quantity * (mark - trade['price'])
    return spread + trade['fee_quote']


def calculate(store, payload, cancel=lambda: False, progress=lambda done, total: None):
    zones = _zones(payload['zones'])
    settings = dict(payload['settings'])
    initial = simulation.number(settings.get('investment'), 'Начальный капитал', 1e-12)
    all_bars, normalized, manifest = experiments.prepare(store, dict(
        settings={**settings, **{key: zones[0][key] for key in ('lower', 'upper', 'intervals')}},
        start=zones[0]['start'], end=zones[-1]['end']))
    step = manifest['base_seconds']
    for index, zone in enumerate(zones, 1):
        if zone['start'] % step or zone['end'] % step:
            raise ValueError(f'Зона {index}: время границ должно совпадать с исходными свечами ({step} с)')
        if zone['start'] < manifest['start'] or zone['end'] > manifest['end']:
            raise ValueError(f'Зона {index}: выход за пределы котировок')
    active_seconds = sum(zone['end'] - zone['start'] for zone in zones)
    outside_seconds = 0
    for zone in zones:
        left = (zone['start'] - manifest['start']) // step
        right = (zone['end'] - manifest['start']) // step
        outside_seconds += step * sum(1 for bar in all_bars[left:right]
                                      if bar['close'] < zone['lower'] or bar['close'] > zone['upper'])
    total_bars = sum((z['end'] - z['start']) // step for z in zones) * 2
    complete = 0
    outcomes = {}
    for policy in ('liquidate', 'carry'):
        cash, base, basis, dust, dust_basis = initial, 0., 0., 0., 0.
        previous_equity = initial
        stages, events, timeline = [], [], []
        total_fees = transition_cost = 0.
        global_peak = initial
        for index, zone in enumerate(zones):
            if cancel():
                raise simulation.Cancelled('Расчёт зон отменён')
            left = (zone['start'] - manifest['start']) // step
            right = (zone['end'] - manifest['start']) // step
            bars = all_bars[left:right]
            if not bars or bars[0]['t'] != zone['start'] or bars[-1]['t'] + step != zone['end']:
                raise ValueError(f'Зона {index+1}: исходные свечи не покрывают выбранное время')
            first, last = bars[0]['open'], bars[-1]['close']
            opening_equity = cash + (base + dust) * first
            gap_pnl = opening_equity - previous_equity
            stage_settings = {**normalized, **{key: zone[key] for key in ('lower', 'upper', 'intervals')},
                              'investment': cash + base * first,
                              'end_mode': 'liquidate' if policy == 'liquidate' and index < len(zones)-1
                              else settings.get('end_mode', 'mark') if index == len(zones)-1 else 'mark'}
            opening = dict(cash=cash, base=base, basis=basis) if policy == 'carry' and index else None
            if policy == 'liquidate' and index:
                stage_settings['investment'] = cash
            offset = complete
            prior_dust = dust
            run = simulation.simulate(bars, stage_settings, cancel=cancel, opening=opening,
                                      progress=lambda done, length, offset=offset: progress(offset+done, total_bars))
            complete += len(bars)
            metrics = run['metrics']
            cash, base, basis = metrics['cash'], metrics['base'], metrics['basis']
            residual_sale = None
            slip = normalized['slippage_bps'] / 10000
            if policy == 'liquidate' and index < len(zones)-1:
                dust += base
                dust_basis += basis
                base = basis = 0.
                exit_price = last * (1-slip)
                quantity = simulation.round_step(dust, normalized['quantity_step'])
                if quantity > 0 and quantity * exit_price + simulation.EPS >= normalized['min_notional']:
                    before = dust
                    cost_basis = dust_basis * quantity / before
                    gross = quantity * exit_price
                    paid_fee = gross * normalized['taker_fee_pct'] / 100
                    cash += gross - paid_fee
                    dust = max(0., dust - quantity)
                    dust_basis = max(0., dust_basis - cost_basis)
                    residual_sale = dict(id=f'{policy}-{index+1}-dust',zone=index+1,policy=policy,
                                         side='SELL',quantity=quantity,price=exit_price,t=zone['end'],
                                         phase=4,kind='dust_liquidation',fee_asset=normalized['quote_asset'],
                                         fee_amount=paid_fee,fee_quote=paid_fee,cycle_id=None,
                                         realized_pnl_delta=gross-paid_fee-cost_basis,cycle_pnl=None)
            fee = metrics['fees_quote'] + (residual_sale['fee_quote'] if residual_sale else 0.)
            total_fees += fee
            handoff_cost = sum(_transition_cost(t, t['price'] / (1+slip if t['side']=='BUY' else 1-slip))
                               for t in run['trades'] if
                               (policy == 'liquidate' and ((index < len(zones)-1 and t['kind'] == 'end')
                                                           or (index > 0 and t['kind'] == 'initial')))
                               or (policy == 'carry' and index > 0 and t['kind'] == 'rebalance'))
            if residual_sale:
                handoff_cost += _transition_cost(residual_sale, last)
            transition_cost += handoff_cost
            final_equity = cash + (base+dust)*last
            for item, bar in zip(run['equity'], bars):
                value = item['value'] + prior_dust * bar['close']
                global_peak = max(global_peak, value)
                timeline.append({**item, 'value': value, 'cash': item['cash'], 'base': item['base']+prior_dust,
                                 'drawdown': (value/global_peak-1)*100, 'zone': index+1, 'policy': policy})
            if residual_sale:
                global_peak=max(global_peak,final_equity)
                timeline.append(dict(t=zone['end'],value=final_equity,cash=cash,base=base+dust,
                                     drawdown=(final_equity/global_peak-1)*100,zone=index+1,policy=policy))
            for trade in run['trades']:
                events.append({**trade, 'zone': index+1, 'policy': policy,
                               'id': f"{policy}-{index+1}-{trade['id']}"})
            if residual_sale:
                events.append(residual_sale)
            stages.append(dict(zone=index+1, bounds=zone, opening_equity=opening_equity,
                               gap_pnl=gap_pnl, final_equity=final_equity,
                               pnl=final_equity-opening_equity, fees_quote=fee,
                               transition_cost_quote=handoff_cost, cash=cash, base=base+dust,
                               dust_base=dust, fills=len(run['trades'])+(1 if residual_sale else 0),
                               grid_metrics=metrics, grid_metrics_scope='active_grid_only_excludes_residuals',
                               status=run['status'],
                               levels=run['levels']))
            previous_equity = final_equity
        final = stages[-1]['final_equity']
        outcomes[policy] = dict(stages=stages, trades=events, equity=timeline,
                                metrics=dict(initial_equity=initial, final_equity=final,
                                             total_pnl=final-initial, return_pct=(final/initial-1)*100,
                                             fees_quote=total_fees,
                                             transition_cost_quote=transition_cost,
                                             fills=len(events), cash=cash, base=base+dust,
                                             max_close_drawdown_pct=min((p['drawdown'] for p in timeline), default=0.)*-1))
    progress(total_bars, total_bars)
    return dict(kind='zones', zones=zones, settings=normalized, manifest=manifest,
                activity=dict(active_days=active_seconds / 86400,
                              outside_days=outside_seconds / 86400,
                              outside_definition='Исходные свечи в границах зон с закрытием ниже нижней или выше верхней цены.'),
                policies=outcomes, start=zones[0]['start'], end=zones[-1]['end'],
                model_version=simulation.VERSION, identity_verified=False,
                warnings=['Переходы по OHLC-модели; очередь заявок, частичные исполнения и BNB не моделируются.',
                          'Просадка общей цепочки рассчитана по закрытиям свечей.',
                          'Непродаваемый остаток base переоценивается отдельно; накопившийся продаваемый объём ликвидируется на переходе.',
                          'grid_metrics каждого этапа относятся только к активной сетке; итоговые поля этапа включают остатки и переходы.'])
