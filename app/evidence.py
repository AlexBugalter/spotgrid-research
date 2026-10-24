"""Load optional user-provided reference profiles and orders from local data."""
import csv
import json
from datetime import datetime, timezone

from .market import DATA

EVIDENCE = DATA / 'user_evidence'


def profiles():
    """Return locally configured reference profiles; public source ships none."""
    path = EVIDENCE / 'profiles.json'
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise ValueError('Локальные эталонные профили должны быть списком объектов')
    return data


def orders(strategy):
    """Read matching local normalized Binance executions when supplied."""
    path = EVIDENCE / 'normalized_orders.csv'
    if strategy['venue'] != 'binance' or strategy.get('custom') or not path.is_file():
        return []
    rows = []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            if row.get('group_id_inferred') != strategy['id']:
                continue
            executed = float(row['executed_quantity'])
            rows.append(dict(id=row['order_id'], side=row['side'], type=row['order_type'],
                             t=int(datetime.fromisoformat(row['event_time_utc_assumed']).replace(tzinfo=timezone.utc).timestamp()),
                             created=int(datetime.fromisoformat(row['created_utc_assumed']).replace(tzinfo=timezone.utc).timestamp()),
                             quantity=row['executed_quantity'], ordered_quantity=row['quantity'],
                             price=row['average_price'], limit_price=row['limit_price'],
                             status='Исполнен' if executed == float(row['quantity']) else 'Статус неизвестен',
                             source=row['source'], source_line=int(row['source_line'])))
    return sorted(rows, key=lambda row: (row['t'], row['id']))
