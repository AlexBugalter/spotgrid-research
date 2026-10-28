"""Auditable OHLC grid model. It does not claim exchange execution identity."""
import bisect
import math
from decimal import Decimal as D, ROUND_FLOOR, ROUND_CEILING

VERSION='ohlc-grid-0.3'
EPS=1e-8


class Cancelled(Exception):
    pass


def synthetic_ohlc_path(open_price,high,low,close,subdivisions=16):
    """Return deterministic linear samples along Open -> Low -> High -> Close."""
    if isinstance(subdivisions,bool) or not isinstance(subdivisions,int) or subdivisions<1:
        raise ValueError('Количество подотрезков должно быть целым числом не меньше 1')
    opening=number(open_price,'Open',1e-12)
    high=number(high,'High',1e-12)
    low=number(low,'Low',1e-12)
    closing=number(close,'Close',1e-12)
    if low>min(opening,closing) or high<max(opening,closing) or low>high:
        raise ValueError('Некорректные границы OHLC')
    points=[opening]
    for target in (low,high,closing):
        start=points[-1]
        points.extend(start+(target-start)*i/subdivisions for i in range(1,subdivisions+1))
    return points


def number(value,name,minimum=0,maximum=math.inf):
    try:
        x=float(value)
    except (ValueError,TypeError) as exc:
        raise ValueError(f'{name}: требуется число') from exc
    if isinstance(value,bool) or not math.isfinite(x) or not minimum<=x<=maximum:
        raise ValueError(f'{name}: недопустимое значение')
    return x


def round_step(value,step,up=False):
    return float((D(str(value))/D(str(step))).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR)*D(str(step)))


def normalize(data):
    c=dict(data)
    c.setdefault('quote_asset','USDT')
    c.setdefault('base_asset',c.get('symbol','').removesuffix('USDT'))
    if c.get('venue') not in ('binance','bybit'):
        raise ValueError('Выберите Binance или Bybit')
    if c.get('mode') not in ('arithmetic','geometric'):
        raise ValueError('Для расчёта выберите режим сетки')
    if c['venue']=='bybit' and c['mode']=='geometric':
        raise ValueError('Геометрический Spot-режим Bybit не подтверждён; выберите арифметический')
    if c.get('trailing_up'):
        raise ValueError('Trailing Up ещё не моделируется. Отключите его для статической сетки')
    for key in ('lower','upper','investment','price_tick','quantity_step'):
        c[key]=number(c.get(key),key,1e-12)
    if c['upper']<=c['lower']:
        raise ValueError('Верхняя цена должна быть выше нижней')
    maximum_grids=200 if c['venue']=='bybit' else 500
    n=number(c.get('intervals'),f'Количество сеток (2–{maximum_grids})',2,maximum_grids)
    if n!=int(n):
        raise ValueError('Количество сеток должно быть целым')
    c['intervals']=int(n)
    c['fee_pct']=number(c.get('fee_pct',.1),'Maker fee',0,4.99)
    c['taker_fee_pct']=number(c.get('taker_fee_pct',c['fee_pct']),'Taker fee',0,4.99)
    c['slippage_bps']=number(c.get('slippage_bps',0),'Проскальзывание',0,1000)
    c['reserve_pct']=number(c.get('reserve_pct',1 if c['venue']=='binance' else 0),'Резерв USDT',0,20)
    c['base_reserve_orders']=number(c.get('base_reserve_orders',1 if c['venue']=='binance' else 0),'Резерв base',0,10)
    c['min_notional']=number(c.get('min_notional',5),'Минимальная сумма',0)
    c['path']=c.get('path','olhc')
    c['end_mode']=c.get('end_mode','mark')
    if c['path'] not in ('olhc','ohlc','synthetic') or c['end_mode'] not in ('mark','liquidate'):
        raise ValueError('Неизвестная модель исполнения / завершения')
    for key in ('trigger_price','take_profit','stop_loss'):
        c[key]=None if c.get(key) in (None,'') else number(c[key],key,1e-12)
    if c['trigger_price'] is not None and not c['lower']<=c['trigger_price']<=c['upper']:
        raise ValueError('Цена активации должна находиться внутри диапазона сетки')
    if c['stop_loss'] is not None and c['take_profit'] is not None and c['stop_loss']>=c['take_profit']:
        raise ValueError('Stop Loss должен быть ниже Take Profit')
    c['sell_all_on_stop']=bool(c.get('sell_all_on_stop',False))
    return c


def levels_for(c):
    lo,hi,n=D(str(c['lower'])),D(str(c['upper'])),c['intervals']
    if c['mode']=='arithmetic':
        raw=[lo+(hi-lo)*i/n for i in range(n+1)]
    else:
        raw=[D(str(float(lo)*(float(hi/lo)**(i/n)))) for i in range(n+1)]
        raw[0],raw[-1]=lo,hi
    levels=[round_step(x,c['price_tick']) for x in raw]
    if levels[0]<=0 or any(a>=b for a,b in zip(levels,levels[1:])):
        raise ValueError('После округления уровни сетки совпали')
    f=c['fee_pct']/100
    if any(b*(1-f)*(1-f)<=a for a,b in zip(levels,levels[1:])):
        raise ValueError('Шаг сетки не покрывает комиссии двух исполнений')
    return levels


class Grid:
    def __init__(self,c,details=True,opening=None,opening_price=None):
        self.c=c
        self.levels=levels_for(c)
        self.maker=c['fee_pct']/100
        self.taker=c['taker_fee_pct']/100
        self.slip=c['slippage_bps']/10000
        self.step=c['quantity_step']
        self.cash=float(opening['cash']) if opening else c['investment']
        self.base=float(opening['base']) if opening else 0.
        self.basis=float(opening['basis']) if opening else 0.
        self.inherited=opening is not None
        self.reserved_cash=0.; self.reserved_base=0.
        self.orders={}; self.trades=[]; self.equity=[]; self.details=details
        self.fees=0.; self.realized=0.; self.grid_profit=0.; self.cycles=0
        self.fills=0; self.blocked=0; self.turnover=0.; self.q=0.
        self.active=False; self.activated=False; self.status='waiting'
        self.peak=self.cash+self.base*(opening_price or 0) if opening else self.cash
        self.max_drawdown=0.; self.max_drawdown_abs=0.; self.t=0; self.phase=0
        self.start_price=None; self.activation_time=None; self.refills=0

    def mark(self,price):
        value=self.cash+self.base*price
        self.peak=max(self.peak,value)
        drawdown=max(0.,self.peak-value)
        self.max_drawdown_abs=max(self.max_drawdown_abs,drawdown)
        self.max_drawdown=max(self.max_drawdown,drawdown/self.peak if self.peak else 0.)
        if self.cash < -EPS or self.base < -EPS or self.reserved_cash>self.cash+EPS or self.reserved_base>self.base+EPS:
            raise ArithmeticError('Нарушен баланс активов или резерва')
        return value

    def trade(self,side,qty,price,fee,kind,cycle_cost=None,cycle_id=None):
        notional=qty*price
        realized_before=self.realized
        if side=='BUY':
            if notional>self.cash-self.reserved_cash+EPS:
                return False
            self.cash-=notional
            self.base+=qty*(1-fee)
            self.basis+=notional
            fee_asset=self.c['base_asset']
            fee_amount=qty*fee
        else:
            if qty>self.base-self.reserved_base+EPS:
                return False
            cost=self.basis*qty/self.base if self.base else 0
            proceeds=notional*(1-fee)
            self.base-=qty; self.basis=max(0.,self.basis-cost)
            self.cash+=proceeds; self.realized+=proceeds-cost
            fee_asset=self.c['quote_asset']; fee_amount=notional*fee
            if cycle_cost is not None:
                self.cycles+=1; self.grid_profit+=proceeds-cycle_cost
        self.fees+=notional*fee; self.turnover+=notional; self.fills+=1
        if self.details:
            self.trades.append(dict(id=f'sim-{self.fills}',side=side,quantity=qty,price=price,t=self.t,
                                    phase=self.phase,kind=kind,fee_asset=fee_asset,fee_amount=fee_amount,
                                    fee_quote=notional*fee,cycle_id=cycle_id,
                                    realized_pnl_delta=self.realized-realized_before,
                                    cycle_pnl=self.realized-realized_before if cycle_id and side=='SELL' else None))
        self.mark(price)
        return True

    def activate(self,price):
        if self.inherited:
            return self.activate_inherited(price)
        gap=bisect.bisect_left(self.levels,price)
        gap=min(gap,len(self.levels)-1)
        sells=len(self.levels)-gap-1
        market_price=price*(1+self.slip)
        reserve=self.c['base_reserve_orders'] if self.c['venue']=='binance' else 0
        # Binance holds fixed sell quantities plus an explicit fee buffer.
        denom=sum(self.levels[:gap])+market_price*((sells+reserve)/(1-self.taker) if self.c['venue']=='binance' else sells)
        self.q=round_step(self.c['investment']*(1-self.c['reserve_pct']/100)/denom,self.step)
        def initial(q):
            return round_step((sells+reserve)*q/(1-self.taker),self.step,True) if self.c['venue']=='binance' else sells*q
        while self.q>0 and initial(self.q)*market_price+self.q*sum(self.levels[:gap])>self.cash*(1-self.c['reserve_pct']/100)+EPS:
            self.q=round_step(max(0,self.q-self.step),self.step)
        sell_q=self.q if self.c['venue']=='binance' else round_step(self.q*(1-self.maker),self.step)
        if self.q<=0 or sell_q<=0 or min(self.q,sell_q)*self.levels[0]+EPS<self.c['min_notional']:
            raise ValueError('Капитала недостаточно: размер ордера ниже минимальной суммы после округления')
        gross=initial(self.q)
        if gross and gross*market_price+EPS<self.c['min_notional']:
            raise ValueError('Начальная покупка меньше минимальной суммы ордера')
        if gross and not self.trade('BUY',gross,market_price,self.taker,'initial'):
            raise ValueError('Недостаточно средств для начальной покупки')
        self.orders={}
        for i in range(gap):
            self.orders[i]=dict(side='BUY',quantity=self.q,cycle_cost=None)
            self.reserved_cash+=self.q*self.levels[i]
        initial_sell_q=self.q if self.c['venue']=='binance' else round_step(self.q*(1-self.taker),self.step)
        if initial_sell_q*self.levels[0]+EPS<self.c['min_notional']:
            raise ValueError('Начальная продажа после комиссии ниже минимального ордера')
        for i in range(gap+1,len(self.levels)):
            self.orders[i]=dict(side='SELL',quantity=initial_sell_q,cycle_cost=None)
            self.reserved_base+=initial_sell_q
        self.activated=True; self.active=True; self.status='running'
        self.start_price=price; self.activation_time=self.t
        self.mark(price)

    def activate_inherited(self,price):
        """Rebalance transferred spot holdings only as much as a new grid needs."""
        gap=min(bisect.bisect_left(self.levels,price),len(self.levels)-1)
        sells=len(self.levels)-gap-1
        market_buy=price*(1+self.slip)
        market_sell=price*(1-self.slip)
        equity=self.cash+self.base*price
        reserve=self.c['base_reserve_orders'] if self.c['venue']=='binance' else 0
        denom=sum(self.levels[:gap])+market_buy*((sells+reserve)/(1-self.taker) if self.c['venue']=='binance' else sells)
        max_q=round_step(equity*(1-self.c['reserve_pct']/100)/denom,self.step)
        def position(q):
            sell_q=q if self.c['venue']=='binance' else round_step(q*(1-self.taker),self.step)
            target=sells*sell_q+reserve*q
            if target>self.base+EPS:
                gross=round_step((target-self.base)/(1-self.taker),self.step,True)
                gross=max(gross,round_step(self.c['min_notional']/market_buy,self.step,True))
                cash=self.cash-gross*market_buy
                base=self.base+gross*(1-self.taker)
                side='BUY';quantity=gross
            else:
                quantity=round_step(max(0,self.base-target),self.step)
                if quantity*market_sell+EPS<self.c['min_notional']:quantity=0.
                cash=self.cash+quantity*market_sell*(1-self.taker)
                base=self.base-quantity
                side='SELL' if quantity else None
            needed=q*sum(self.levels[:gap])+equity*self.c['reserve_pct']/100
            return cash,base,target,sell_q,side,quantity,needed
        high=max(0,int(round(max_q/self.step)))
        low=0
        while low<high:
            middle=(low+high+1)//2
            cash,base,target,sell_q,_,_,needed=position(middle*self.step)
            if cash+EPS>=needed and base+EPS>=target:low=middle
            else:high=middle-1
        self.q=round_step(low*self.step,self.step)
        cash,base,target,sell_q,side,quantity,needed=position(self.q)
        if (self.q<=0 or sell_q<=0 or min(self.q,sell_q)*self.levels[0]+EPS<self.c['min_notional']
                or cash+EPS<needed or base+EPS<target):
            raise ValueError('После переноса активов капитала недостаточно для новой сетки и минимального ордера')
        if quantity and not self.trade(side,quantity,market_buy if side=='BUY' else market_sell,self.taker,'rebalance'):
            raise ArithmeticError('Не удалось перебалансировать активы при переходе между зонами')
        self.orders={}
        for i in range(gap):
            self.orders[i]=dict(side='BUY',quantity=self.q,cycle_cost=None)
            self.reserved_cash+=self.q*self.levels[i]
        for i in range(gap+1,len(self.levels)):
            self.orders[i]=dict(side='SELL',quantity=sell_q,cycle_cost=None)
            self.reserved_base+=sell_q
        self.activated=True;self.active=True;self.status='running'
        self.start_price=price;self.activation_time=self.t
        self.mark(price)

    def refill(self,price):
        if self.c['venue']!='binance':
            return
        target=self.q*self.c['base_reserve_orders']
        free=self.base-self.reserved_base
        if free+EPS>=target/2:
            return
        gross=round_step((target-free)/(1-self.taker),self.step,True)
        market_price=price*(1+self.slip)
        gross=max(gross,round_step(self.c['min_notional']/market_price,self.step,True))
        if not self.trade('BUY',gross,market_price,self.taker,'reserve'):
            self.blocked+=1
        else:
            self.refills+=1

    def fill(self,index):
        order=self.orders.pop(index)
        side,qty=order['side'],order['quantity']; price=self.levels[index]
        cycle_id=order.get('cycle_id')
        if side=='BUY':cycle_id=f'cycle-{self.fills+1}'
        if side=='BUY':
            self.reserved_cash=max(0.,self.reserved_cash-qty*price)
        else:
            self.reserved_base=max(0.,self.reserved_base-qty)
        if not self.trade(side,qty,price,self.maker,'grid',order['cycle_cost'],cycle_id):
            self.blocked+=1
            return
        other=index+1 if side=='BUY' else index-1
        if not 0<=other<len(self.levels) or other in self.orders:
            raise ArithmeticError('Нарушен переход к соседнему уровню')
        if side=='BUY':
            quantity=self.q if self.c['venue']=='binance' else round_step(qty*(1-self.maker),self.step)
            extra=max(0.,quantity-qty*(1-self.maker))
            cost=qty*price+extra*(self.basis/self.base if self.base else price)
            if quantity<=self.base-self.reserved_base+EPS:
                self.orders[other]=dict(side='SELL',quantity=quantity,cycle_cost=cost,cycle_id=cycle_id)
                self.reserved_base+=quantity
            else:
                self.blocked+=1
            self.refill(price)
        else:
            cost=self.q*self.levels[other]
            if cost<=self.cash-self.reserved_cash+EPS:
                self.orders[other]=dict(side='BUY',quantity=self.q,cycle_cost=None)
                self.reserved_cash+=cost
            else:
                self.blocked+=1
        self.mark(price)

    def liquidate(self,price,kind):
        qty=round_step(max(0,self.base),self.step)
        actual=price*(1-self.slip)
        if qty>0 and qty*actual+EPS>=self.c['min_notional']:
            if not self.trade('SELL',qty,actual,self.taker,kind):
                raise ArithmeticError('Не удалось продать доступный базовый актив')

    def stop(self,price,reason):
        self.orders.clear(); self.reserved_base=0.; self.reserved_cash=0.
        self.active=False; self.status=reason
        if self.c['sell_all_on_stop']:
            self.liquidate(price,'stop')

    def segment(self,a,b,liquid=True):
        if not liquid:
            return
        if not self.activated:
            target=self.c['trigger_price']
            if target is None:
                target=max(self.levels[0],min(self.levels[-1],a))
            if min(a,b)<=target<=max(a,b):
                self.activate(target); a=target
        if not self.active:
            return
        sl,tp=self.c['stop_loss'],self.c['take_profit']
        if sl is not None and a<=sl:
            self.stop(a,'stop_loss'); return
        if tp is not None and a>=tp:
            self.stop(a,'take_profit'); return
        stop_price=None; reason=None
        for x,name in ((sl,'stop_loss'),(tp,'take_profit')):
            if x is not None and min(a,b)<=x<=max(a,b):
                if stop_price is None or abs(x-a)<abs(stop_price-a):
                    stop_price,reason=x,name
        end=stop_price if stop_price is not None else b
        if b>a:
            indexes=range(bisect.bisect_left(self.levels,a),bisect.bisect_right(self.levels,end))
            side='SELL'
        elif b<a:
            indexes=range(bisect.bisect_right(self.levels,a)-1,bisect.bisect_left(self.levels,end)-1,-1)
            side='BUY'
        else:
            indexes=[]; side=None
        for i in indexes:
            if stop_price is not None and abs(self.levels[i]-stop_price)<1e-10:
                break
            if i in self.orders and self.orders[i]['side']==side:
                self.fill(i)
        self.mark(end)
        if stop_price is not None:
            self.stop(stop_price,reason)


def simulate(bars,settings,details=True,cancel=lambda:False,progress=lambda done,total:None,opening=None):
    c=normalize(settings)
    if not bars:
        raise ValueError('Нет котировок для расчёта')
    if opening is not None:
        if not isinstance(opening,dict):raise ValueError('Начальные активы должны быть объектом')
        cash=number(opening.get('cash'),'Начальный quote')
        base=number(opening.get('base'),'Начальный base')
        basis=number(opening.get('basis'),'Себестоимость base')
        if base<=EPS and basis>EPS:raise ValueError('Себестоимость без базового актива')
        opening=dict(cash=cash,base=base,basis=basis)
        if not math.isclose(cash+base*bars[0]['open'],c['investment'],rel_tol=1e-9,abs_tol=1e-6):
            raise ValueError('Начальный капитал не совпадает с переданными активами')
    grid=Grid(c,details,opening,bars[0]['open'])
    initial_unrealized=(opening['base']*bars[0]['open']-opening['basis']) if opening else 0.
    outside=0; previous=bars[0]['open']; progress_every=max(256,math.ceil(len(bars)/500))
    for index,bar in enumerate(bars):
        if index%256==0 and cancel():
            raise Cancelled('Расчёт отменён')
        grid.t=bar['t']; grid.phase=0
        grid.segment(previous,bar['open'],bar['volume']>0)
        if not grid.activated and bar['volume']>0:
            grid.segment(bar['open'],bar['open'])
        if c['path']=='olhc':
            path=[bar[k] for k in ('open','low','high','close')]
        elif c['path']=='ohlc':
            path=[bar[k] for k in ('open','high','low','close')]
        else:
            synthetic=synthetic_ohlc_path(bar['open'],bar['high'],bar['low'],bar['close'])
            # Grid.segment traverses each leg continuously, so its 16 linear
            # subdivisions are equivalent to the four OHLC anchor points.
            path=[synthetic[index] for index in (0,16,32,48)]
        for phase,(a,b) in enumerate(zip(path,path[1:]),1):
            grid.phase=phase
            grid.segment(a,b,bar['volume']>0)
        value=grid.mark(bar['close'])
        if details:
            grid.equity.append(dict(t=bar['t']+bar['seconds'],value=value,cash=grid.cash,base=grid.base,
                                    drawdown=(value/grid.peak-1)*100,fills_seen=grid.fills))
        outside+=not(grid.levels[0]<=bar['close']<=grid.levels[-1])
        previous=bar['close']
        if (index+1)%progress_every==0 or index+1==len(bars):progress(index+1,len(bars))
    last=bars[-1]
    grid.t=last['t']+last['seconds']; grid.phase=4
    if c['end_mode']=='liquidate':
        grid.orders.clear();grid.reserved_cash=0.;grid.reserved_base=0.
        grid.liquidate(last['close'],'end')
        if details:
            grid.equity[-1].update(value=grid.mark(last['close']),cash=grid.cash,base=grid.base,
                                   drawdown=(grid.mark(last['close'])/grid.peak-1)*100,fills_seen=grid.fills)
    final=grid.mark(last['close']); unrealized=grid.base*last['close']-grid.basis
    if abs(final-c['investment']-grid.realized-unrealized+initial_unrealized)>max(1e-6,c['investment']*1e-9):
        raise ArithmeticError('Не сошлась сверка реализованного и нереализованного PnL')
    bh_price=bars[0]['open']*(1+grid.slip)
    bh_qty=round_step(c['investment']/bh_price,grid.step)
    bh_cash=c['investment']-bh_qty*bh_price
    bh_base=bh_qty*(1-grid.taker)
    if c['end_mode']=='liquidate':
        sale=round_step(bh_base,grid.step)
        if sale*last['close']*(1-grid.slip)+EPS>=c['min_notional']:
            bh_cash+=sale*last['close']*(1-grid.slip)*(1-grid.taker);bh_base-=sale
    metrics=dict(final_equity=final,total_pnl=final-c['investment'],return_pct=(final/c['investment']-1)*100,
                 max_drawdown_pct=grid.max_drawdown*100,max_drawdown_abs=grid.max_drawdown_abs,
                 realized_pnl=grid.realized,unrealized_pnl=unrealized,
                 grid_profit_model=grid.grid_profit,fees_quote=grid.fees,turnover=grid.turnover,
                 fills=grid.fills,cycles=grid.cycles,cash=grid.cash,base=grid.base,
                 basis=grid.basis,opening_unrealized_pnl=initial_unrealized,
                 quantity_per_buy=grid.q,blocked_orders=grid.blocked,reserve_refills=grid.refills,
                 outside_range_pct=outside/len(bars)*100,buy_hold_equity=bh_cash+bh_base*last['close'],
                 buy_hold_return_pct=((bh_cash+bh_base*last['close'])/c['investment']-1)*100,
                 cash_equity=c['investment'],bars=len(bars))
    warnings=['Исследовательская OHLC-модель: очередь, частичные исполнения и BNB не моделируются.',
              'Время маркера — начало свечи; фактический момент внутри неё неизвестен.',
              'Один выбранный путь OHLC не является гарантированной верхней или нижней оценкой.',
              'Снимок tick/step/min notional не подтверждает исторические фильтры биржи.']
    if c['path']=='synthetic':
        warnings.append('Синтетический путь строит 48 линейных отрезков Open → Low → High → Close. Его исполнения эквивалентны OLHC в текущем движке; фактические тики не восстанавливаются.')
    if grid.blocked:
        warnings.append(f'Не размещено заявок / пополнений резерва из-за нехватки средств: {grid.blocked}.')
    return dict(model_version=VERSION,identity_verified=False,config=c,opening=opening,levels=grid.levels,status='period_end' if grid.active else grid.status,
                activation_time=grid.activation_time,metrics=metrics,trades=grid.trades,equity=grid.equity,
                warnings=warnings,start=bars[0]['t'],end=last['t']+last['seconds'],base_seconds=bars[0]['seconds'])
