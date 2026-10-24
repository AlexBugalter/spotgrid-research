"""Identified spot candles, immutable raw archives, and local SQLite storage."""
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
FIELDS = ('t', 'open', 'high', 'low', 'close', 'volume', 'seconds')
MAX_IMPORT_FILE_BYTES = 60_000_000
MAX_IMPORT_CSV_BYTES = 250_000_000


def utc_now():
    return datetime.now(timezone.utc)


def timestamp(value):
    value = str(value).strip()
    try:
        n = float(value)
    except ValueError:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return int(parsed.replace(tzinfo=timezone.utc).timestamp() if parsed.tzinfo is None else parsed.timestamp())
    if not math.isfinite(n):
        raise ValueError('Некорректное время')
    return int(n / (1e6 if n >= 1e14 else 1e3 if n >= 1e11 else 1))


def validate(venue, symbol):
    if venue not in ('binance', 'bybit') or not re.fullmatch(r'[A-Z0-9]{5,24}', symbol):
        raise ValueError('Некорректная биржа или пара')


def parse_csv(text, seconds=60):
    if seconds not in (1, 60, 300, 900, 1800, 3600, 14400, 86400):
        raise ValueError('Неподдерживаемый период исходных свечей')
    reader = csv.reader(io.StringIO(text.lstrip('\ufeff')))
    records = [r for r in reader if r and any(x.strip() for x in r)]
    if not records:
        raise ValueError('CSV пуст')
    header = [x.strip().lower() for x in records[0]]
    named = 'open' in header and 'close' in header
    if named:
        time_name = next((x for x in ('timestamp', 'open_time', 'time', 'date', 't') if x in header), None)
        if not time_name or not all(x in header for x in ('open', 'high', 'low', 'close', 'volume')):
            raise ValueError('Нужны timestamp, open, high, low, close, volume')
        indexes = [header.index(x) for x in (time_name, 'open', 'high', 'low', 'close', 'volume')]
        records = records[1:]
    else:
        indexes = range(6)
    unique = {}
    for line, values in enumerate(records, 2 if named else 1):
        try:
            raw = [values[i].strip() for i in indexes]
            t = timestamp(raw[0])
            o, h, l, c, v = map(float, raw[1:])
            if (not all(math.isfinite(x) for x in (o,h,l,c,v)) or min(o,h,l,c) <= 0
                    or v < 0 or l > min(o,c) or h < max(o,c) or l > h or t % seconds):
                raise ValueError('Нарушена структура OHLCV или выравнивание времени')
            row = dict(zip(FIELDS, (t,o,h,l,c,v,seconds)))
            if t in unique and unique[t] != row:
                raise ValueError('Конфликтующие свечи одного времени')
            unique[t] = row
        except (ValueError, IndexError) as exc:
            raise ValueError(f'CSV, строка {line}: {exc}') from exc
    return sorted(unique.values(), key=lambda r: r['t'])


def import_quote_file(store, venue, symbol, name, payload, seconds=60):
    """Validate/import a CSV or a ZIP containing exactly one CSV, without extracting paths."""
    validate(venue, symbol)
    filename = str(name).replace('\\', '/').split('/')[-1][:150]
    if not filename:
        raise ValueError('Не указано имя CSV/ZIP-файла')
    suffix = Path(filename).suffix.lower()
    if suffix not in ('.csv', '.zip'):
        raise ValueError('Выберите файл .csv или ZIP-архив с одним CSV котировок')
    if not isinstance(payload, bytes) or not payload:
        raise ValueError('Файл котировок пуст')
    if len(payload) > MAX_IMPORT_FILE_BYTES:
        raise ValueError('Файл больше 60 MB. Разделите его на части.')
    digest = hashlib.sha256(payload).hexdigest()
    if suffix == '.zip':
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                members = [entry for entry in archive.infolist()
                           if not entry.is_dir() and Path(entry.filename).suffix.lower() == '.csv']
                if len(members) != 1:
                    raise ValueError('В ZIP должен находиться ровно один CSV-файл котировок')
                member = members[0]
                if member.flag_bits & 1:
                    raise ValueError('Зашифрованные ZIP-архивы не поддерживаются')
                if member.file_size > MAX_IMPORT_CSV_BYTES:
                    raise ValueError('Распакованный CSV больше 250 MB. Разделите архив на части.')
                content = bytearray()
                with archive.open(member, 'r') as source:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        content.extend(chunk)
                        if len(content) > MAX_IMPORT_CSV_BYTES:
                            raise ValueError('Распакованный CSV больше 250 MB. Разделите архив на части.')
                if len(content) != member.file_size:
                    raise ValueError('Размер CSV в ZIP не совпадает с заголовком архива')
            text = bytes(content).decode('utf-8-sig')
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as exc:
            raise ValueError('Архив повреждён или не является ZIP-файлом') from exc
        except UnicodeDecodeError as exc:
            raise ValueError('CSV внутри ZIP должен быть сохранён в UTF-8') from exc
        source_name = filename
    else:
        try:
            text = payload.decode('utf-8-sig')
        except UnicodeDecodeError as exc:
            raise ValueError('CSV должен быть сохранён в UTF-8') from exc
        source_name = filename
    bars = parse_csv(text, int(seconds))
    raw = DATA / 'raw' / 'imports'
    raw.mkdir(parents=True, exist_ok=True)
    (raw / f'{digest}{suffix}').write_bytes(payload)
    added = store.save(venue, symbol, bars, 'Импорт '+source_name, digest)
    return dict(added=added, rows=len(bars), sha256=digest)


class Store:
    def __init__(self, path=None):
        self.path = Path(path or DATA / 'market.sqlite3')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS candles (
              venue TEXT, symbol TEXT, seconds INTEGER, t INTEGER,
              open REAL, high REAL, low REAL, close REAL, volume REAL,
              PRIMARY KEY (venue,symbol,seconds,t));
              CREATE TABLE IF NOT EXISTS sources (
              sha256 TEXT PRIMARY KEY, venue TEXT, symbol TEXT, origin TEXT,
              seconds INTEGER, rows INTEGER, imported_at TEXT);''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, venue, symbol, bars, origin, digest):
        validate(venue, symbol)
        if not bars:
            raise ValueError('Нет свечей для сохранения')
        with self.connect() as db:
            db.execute('CREATE TEMP TABLE incoming (venue,symbol,seconds,t,open,high,low,close,volume)')
            db.executemany('INSERT INTO incoming VALUES (?,?,?,?,?,?,?,?,?)',
                           [(venue,symbol,b['seconds'],b['t'],b['open'],b['high'],b['low'],b['close'],b['volume']) for b in bars])
            conflict = db.execute('''SELECT 1 FROM incoming i JOIN candles c
                ON c.venue=i.venue AND c.symbol=i.symbol AND c.seconds=i.seconds AND c.t=i.t
                WHERE c.open!=i.open OR c.high!=i.high OR c.low!=i.low OR c.close!=i.close OR c.volume!=i.volume LIMIT 1''').fetchone()
            if conflict:
                raise ValueError('Архив конфликтует с ранее сохранёнными свечами; автоматическая замена запрещена')
            before = db.total_changes
            db.execute('INSERT OR IGNORE INTO candles SELECT * FROM incoming')
            inserted = db.total_changes - before
            db.execute('INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?,?,?)',
                       (digest,venue,symbol,origin,bars[0]['seconds'],len(bars),datetime.now(timezone.utc).isoformat()))
        return inserted

    def catalog(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT venue,symbol,seconds,min(t) AS start,max(t)+seconds AS end,count(*) AS rows FROM candles GROUP BY venue,symbol,seconds')]

    def first_gap(self, venue, symbol, seconds=60):
        validate(venue, symbol)
        with self.connect() as db:
            previous = None
            for row in db.execute('SELECT t FROM candles WHERE venue=? AND symbol=? AND seconds=? ORDER BY t',
                                  (venue, symbol, seconds)):
                current = row['t']
                if previous is not None and current > previous + seconds:
                    return previous + seconds
                previous = current
        return None

    def load(self, venue, symbol, start, end, base=60, max_rows=2000000):
        validate(venue, symbol)
        with self.connect() as db:
            count = db.execute('SELECT count(*) FROM candles WHERE venue=? AND symbol=? AND seconds=? AND t>=? AND t<?',
                               (venue,symbol,base,start,end)).fetchone()[0]
            if max_rows is not None and count > max_rows:
                raise ValueError(f'Больше {max_rows:,} свечей в запросе. Сузьте диапазон просмотра.')
            return [dict(r) for r in db.execute('SELECT t,open,high,low,close,volume,seconds FROM candles WHERE venue=? AND symbol=? AND seconds=? AND t>=? AND t<? ORDER BY t',
                                                (venue,symbol,base,start,end))]


def request(url):
    req = urllib.request.Request(url, headers={'User-Agent':'SpotGridResearch/0.1'})
    with urllib.request.urlopen(req, timeout=30) as response:
        data = response.read(120_000_001)
    if len(data) > 120_000_000:
        raise ValueError('Архив больше 120 MB; импортируйте меньшие части')
    return data


def binance_zip(store, symbol, relative, progress):
    url = 'https://data.binance.vision/data/spot/' + relative
    progress('Скачивается ' + relative.split('/')[-1])
    raw = DATA / 'raw' / 'binance' / symbol
    raw.mkdir(parents=True, exist_ok=True)
    target = raw / relative.split('/')[-1]
    checksum_path = target.with_suffix('.zip.CHECKSUM')
    payload = target.read_bytes() if target.exists() else request(url)
    checksum = checksum_path.read_bytes() if checksum_path.exists() else request(url + '.CHECKSUM')
    digest = hashlib.sha256(payload).hexdigest()
    if digest != checksum.decode().split()[0]:
        raise ValueError('SHA-256 архива Binance не совпадает')
    target.write_bytes(payload)
    checksum_path.write_bytes(checksum)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        members = [f for f in archive.infolist() if f.filename.endswith('.csv')]
        if len(members) != 1 or members[0].file_size > 500_000_000:
            raise ValueError('Неожиданная структура ZIP')
        bars = parse_csv(archive.read(members[0]).decode('utf-8-sig'), 60)
    return store.save('binance', symbol, bars, url, digest)


def binance_api_request(url, progress):
    for attempt in range(3):
        try:
            return request(url)
        except urllib.error.HTTPError as exc:
            if exc.code not in (418, 429, 500, 502, 503, 504) or attempt == 2:
                raise
            retry_after = exc.headers.get('Retry-After') if exc.headers else None
            try:
                delay = min(5.0, max(0.0, float(retry_after))) if retry_after else .5 * 2**attempt
            except ValueError:
                delay = .5 * 2**attempt
            progress(f'Binance API HTTP {exc.code}: повтор {attempt + 2}/3 через {delay:g} с')
            time.sleep(delay)


def binance_api_day(store, symbol, start, end, progress):
    """Fetch closed one-minute Spot klines for a bounded recent UTC window."""
    cutoff = min(end, int(utc_now().timestamp() // 60 * 60))
    cursor = ((start + 59) // 60) * 60
    added, warnings = 0, []
    raw = DATA / 'raw' / 'binance' / symbol / 'rest'
    raw.mkdir(parents=True, exist_ok=True)
    while cursor < cutoff:
        url = (f'https://api.binance.com/api/v3/klines?symbol={symbol}&interval=1m'
               f'&startTime={cursor * 1000}&endTime={cutoff * 1000 - 1}&limit=1000')
        progress('Binance Spot API: ' + datetime.fromtimestamp(cursor, timezone.utc).isoformat())
        payload = binance_api_request(url, progress)
        values = json.loads(payload)
        if not isinstance(values, list):
            raise ValueError('Binance Spot API вернул неожиданный формат klines')
        if not values:
            warnings.append('Binance API не вернул свечи с ' + datetime.fromtimestamp(cursor, timezone.utc).isoformat())
            break
        text = '\n'.join(','.join(map(str, row[:6])) for row in values if isinstance(row, list) and len(row) >= 6)
        bars = [bar for bar in parse_csv(text, 60) if cursor <= bar['t'] and bar['t'] + 60 <= cutoff and bar['t'] < end]
        if not bars:
            warnings.append('Binance API не вернул закрытых свечей в запрошенном интервале')
            break
        next_cursor = max(bar['t'] for bar in bars) + 60
        if next_cursor <= cursor:
            raise ValueError('Binance API пагинация не продвигается; остановлена для защиты от зацикливания')
        digest = hashlib.sha256(payload).hexdigest()
        (raw / f'klines-{cursor}-{next_cursor}-{digest[:12]}.json').write_bytes(payload)
        added += store.save('binance', symbol, bars, url, digest)
        cursor = next_cursor
    aligned_start = ((start + 59) // 60) * 60
    bars = store.load('binance', symbol, aligned_start, cutoff, base=60, max_rows=None) if cutoff > aligned_start else []
    expected = max(0, (cutoff - aligned_start) // 60)
    if expected > len(bars):
        warnings.append(f'Binance API: в текущем интервале отсутствуют {expected - len(bars)} минутных свечей; они не синтезированы')
    return {'added': added, 'warnings': warnings}


def bybit_page(url,progress=lambda message:None):
    for attempt in range(3):
        payload=request(url)
        body=json.loads(payload)
        code=body.get('retCode')
        if code==0:
            return payload,body
        folder=DATA/'raw/bybit/errors';folder.mkdir(parents=True,exist_ok=True)
        digest=hashlib.sha256(payload).hexdigest()
        (folder/(digest+'.json')).write_text(json.dumps(dict(url=url,received_at=datetime.now(timezone.utc).isoformat(),
            response=body,sha256=digest),ensure_ascii=False,indent=2),encoding='utf-8')
        if code not in (10000,10006,10016,429) or attempt==2:
            raise ValueError(f"Bybit {code}: {body.get('retMsg','Ошибка')} (попыток: {attempt+1})")
        progress(f'Bybit {code}: временная ошибка; повтор {attempt+2}/3')
        time.sleep(.3*2**attempt)


def download(store, venue, symbol, start, end, progress=lambda text: None):
    validate(venue, symbol)
    if end <= start or end-start > 366*86400:
        raise ValueError('За одну загрузку выберите от одного дня до года; история накапливается')
    added, warnings = 0, []
    now = utc_now()
    recent_cutoff = int(datetime.combine(now.date() - timedelta(days=2), datetime.min.time(), timezone.utc).timestamp())
    if venue == 'binance':
        cursor = datetime.fromtimestamp(start, timezone.utc).replace(day=1, hour=0, minute=0, second=0)
        while cursor.timestamp() < end:
            month = cursor.strftime('%Y-%m')
            next_month = (cursor.replace(day=28)+timedelta(days=4)).replace(day=1)
            relative = f'monthly/klines/{symbol}/1m/{symbol}-1m-{month}.zip'
            try:
                added += binance_zip(store, symbol, relative, progress)
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
                day = max(cursor, datetime.fromtimestamp(start, timezone.utc).replace(hour=0,minute=0,second=0))
                while day.timestamp() < min(end, next_month.timestamp()):
                    date = day.strftime('%Y-%m-%d')
                    try:
                        added += binance_zip(store, symbol, f'daily/klines/{symbol}/1m/{symbol}-1m-{date}.zip', progress)
                    except urllib.error.HTTPError as daily_error:
                        if daily_error.code != 404:
                            raise
                        day_start = int(day.timestamp())
                        day_end = int(min(end, (day + timedelta(days=1)).timestamp()))
                        if day_start >= recent_cutoff and day_start < int(utc_now().timestamp()):
                            result = binance_api_day(store, symbol, max(start, day_start), day_end, progress)
                            added += result['added']
                            warnings.extend(result['warnings'])
                            if not result['added'] and not result['warnings']:
                                warnings.append(f'Архив {date} отсутствует, API не добавил свечей')
                        else:
                            warnings.append(f'Архив {date} отсутствует')
                    day += timedelta(days=1)
            cursor = next_month
    else:
        cursor = start*1000
        cutoff = min(end*1000, int(datetime.now(timezone.utc).timestamp()//60*60)*1000)
        while cursor < cutoff:
            url = f'https://api.bybit.com/v5/market/kline?category=spot&symbol={symbol}&interval=1&start={cursor}&end={min(cutoff-1,cursor+1000*60000-1)}&limit=1000'
            progress('Bybit: ' + datetime.fromtimestamp(cursor/1000,timezone.utc).isoformat())
            payload,body = bybit_page(url,progress)
            values = body['result']['list']
            if not values:
                warnings.append('Пустой участок Bybit: ' + str(cursor))
                cursor += 1000*60000
                continue
            text = '\n'.join(','.join(v[:6]) for v in values)
            bars = [b for b in parse_csv(text,60) if start <= b['t'] < cutoff/1000]
            digest = hashlib.sha256(payload).hexdigest()
            raw = DATA / 'raw' / 'bybit' / symbol
            raw.mkdir(parents=True,exist_ok=True)
            (raw / f'{cursor}.json').write_bytes(payload)
            added += store.save(venue,symbol,bars,url,digest)
            cursor = max(b['t'] for b in bars)*1000+60000
    if not store.load(venue,symbol,start,min(end,start+86400)) and added == 0:
        raise ValueError('За выбранный период котировки не получены. ' + '; '.join(warnings[:3]))
    return {'added':added,'warnings':warnings}
