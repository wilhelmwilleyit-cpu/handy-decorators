# handy-decorators-zmey

[![PyPI](https://img.shields.io/pypi/v/handy-decorators-zmey.svg)](https://pypi.org/project/handy-decorators-zmey/)
[![Python](https://img.shields.io/pypi/pyversions/handy-decorators-zmey.svg)](https://pypi.org/project/handy-decorators-zmey/)
[![License](https://img.shields.io/pypi/l/handy-decorators-zmey.svg)](LICENSE)
[![Docs](https://readthedocs.org/projects/handy-decorators/badge/?version=latest)](https://handy-decorators.readthedocs.io/)

**Production-grade, zero-dependency Python decorators.** Sync + async. Thread-safe. Singleflight cache. 61 tests.

---

## Why handy-decorators-zmey?

The name ``handy-decorators`` on PyPI is taken by an **abandoned package
from 2019** — 3 simple decorators, no types, no async, ``print`` instead
of ``logging``, last release 6 years ago.

**This package is a modern replacement:**

| | handy-decorators (2019) | handy-decorators-zmey |
|---|---|---|
| Decorators | 3 | **8** |
| Async support | ❌ | **✅ every decorator** |
| Type-safe | ❌ | **✅ ParamSpec + py.typed** |
| Thread-safe | ❌ | **✅ RLock + Event** |
| Singleflight | ❌ | **✅ (unique)** |
| TTL / LRU | ❌ | **✅** |
| Retry + backoff + jitter | ❌ | **✅** |
| Timeout | ❌ | **✅** |
| Rate limit | ❌ | **✅ token bucket** |
| Persistent cache | ❌ | **✅ SQLite WAL** |
| Tests | unknown | **✅ 61** |
| Sphinx docs | README | **✅ 9 pages, 0 warnings** |
| Last update | 2019 | **2026** |

If you were looking for the original ``handy-decorators`` — you found a
better one.


## Оглавление

- [Зачем](#зачем)
- [Установка](#установка)
- [Быстрый старт](#быстрый-старт)
- [Как устроено внутри](#как-устроено-внутри)
  - [Общая архитектура](#общая-архитектура)
  - [Определение sync vs async](#определение-sync-vs-async)
  - [`@timer` — как работает](#timer--как-работает)
  - [`@retry` — как работает](#retry--как-работает)
  - [`@cache` — как работает](#cache--как-работает)
  - [Singleflight — как работает](#singleflight--как-работает)
  - [`@memoize_on_disk` — как работает](#memoize_on_disk--как-работает)
  - [`@rate_limit` — как работает](#rate_limit--как-работает)
  - [`@timeout` — как работает](#timeout--как-работает)
  - [`@log_calls` — как работает](#log_calls--как-работает)
  - [`@deprecated` — как работает](#deprecated--как-работает)
- [Исключения](#исключения)
- [Гарантии](#гарантии)
- [Разработка](#разработка)
- [Документация](#документация)
- [Лицензия](#лицензия)

---

## Зачем

Стандартный Python-проект тянет 5+ мелких библиотек для базовых декораторов:
`tenacity` для retry, `cachetools` для кэша, `loguru` для логов,
`func-timeout` для таймаутов, `ratelimit` для rate limiting.

**handy-decorators-zmey заменяет их все, без зависимостей.**

- **Ноль зависимостей** — только stdlib
- **Тип-безопасно** — `ParamSpec` сохраняет сигнатуры для mypy strict и IDE
- **Sync + async** — каждый декоратор работает и с `def`, и с `async def`
- **Thread-safe** — `RLock`, `threading.Event`, token bucket
- **Singleflight в `@cache`** — 20 одновременных вызовов → 1 вычисление
- **Интроспекция** — `functools.wraps`, `__wrapped__`, `__name__`, `__doc__`
- **61 тест** — включая гонки, edge cases, property-тесты

---

## Установка

```bash
pip install handy-decorators-zmey
```

Python **3.10+**. Ноль runtime-зависимостей.

---

## Быстрый старт

```python
from handy import cache, memoize_on_disk, rate_limit, retry, timeout, timer

@timer
@retry(times=5, delay=1, backoff=2, jitter=0.1)
@timeout(seconds=30)
async def fetch(url: str) -> bytes:
    ...

@memoize_on_disk(path="cache.sqlite", ttl=3600)
def expensive_hash(data: bytes) -> str:
    ...

@rate_limit(calls=10, period=1.0, burst=20)
def call_api(endpoint: str) -> dict:
    ...
```

---

## Как устроено внутри

### Общая архитектура

```
handy/
├── __init__.py       публичные экспорты + __version__
├── _utils.py         is_async_callable, humanize_seconds, ensure_hashable
├── decorators.py     сами декораторы + внутренние классы
└── exceptions.py     иерархия исключений
```

Все декораторы следуют одному паттерну:

```python
def timer(func):                              # 1. принимает функцию
    if is_async_callable(func):               # 2. определяет sync/async
        @functools.wraps(func)
        async def async_wrapper(...):         # 3. async-версия
            ...
        return async_wrapper
    @functools.wraps(func)
    def sync_wrapper(...):                    # 4. sync-версия
        ...
    return sync_wrapper
```

`functools.wraps(func)` копирует `__name__`, `__doc__`, `__wrapped__`, `__module__`, `__qualname__` — благодаря этому `inspect.signature()`, `help()`, IDE-подсказки и `pytest` работают корректно.

`ParamSpec` из `typing` (Python 3.10+) сохраняет сигнатуру:

```python
P = ParamSpec("P")
R = TypeVar("R")

def timer(func: Callable[P, R]) -> Callable[P, R]: ...
```

Это значит: если `func` — `def add(a: int, b: int) -> int`, то `timer(add)` тоже `(a: int, b: int) -> int`, а не `(*args, **kwargs) -> Any`. **mypy strict** и **IDE** видят правильные параметры.

---

### Определение sync vs async

```python
def is_async_callable(obj: Any) -> bool:
    if asyncio.iscoroutinefunction(obj):
        return True
    call = getattr(obj, "__call__", None)
    return bool(call and asyncio.iscoroutinefunction(call))
```

Почему не просто `asyncio.iscoroutinefunction`? Потому что `functools.partial(async_fn)` и объекты с `__call__ = async def` не детектятся напрямую. Двойная проверка ловит и их.

---

### `@timer` — как работает

```python
start = time.perf_counter()
try:
    return func(*args, **kwargs)
finally:
    logger.info("%s took %s", func.__name__, 
                humanize_seconds(time.perf_counter() - start))
```

**Ключевые решения**:

1. **`time.perf_counter()`**, а не `time.time()` — monotonic clock, не прыгает при NTP-синхронизации, высокое разрешение (наносекунды на Linux/macOS).
2. **`try/finally`** — время логируется **даже если функция бросила исключение**. Это важно: «сколько времени до падения» — часто нужнее, чем «сколько до успеха».
3. **`humanize_seconds()`** — превращает `0.000234` в `"234.0µs"`, а `125.3` в `"2m5.3s"`. Читаемо в логах.

---

### `@retry` — как работает

Упрощённая схема sync-версии:

```python
current_delay = delay              # стартовая задержка
last_exc = None
for attempt in range(1, times + 1):
    try:
        return func(*args, **kwargs)
    except exceptions as exc:
        last_exc = exc
        if attempt < times:                    # ← не на последней попытке
            if on_retry:
                on_retry(attempt, exc)
            if current_delay > 0:
                time.sleep(current_delay)
            current_delay = min(current_delay * backoff, max_delay)
raise RetryError(func.__name__, times, last_exc) from last_exc
```

**Ключевые решения**:

1. **`on_retry` только когда `attempt < times`** — семантика «**перед следующей** попыткой», а не «после каждой». Если ретраев больше не будет — хук не вызывается. Это была реальная бага, которую smoke-тест поймал.
2. **`raise ... from last_exc`** — сохраняет `__cause__`. В traceback видно **и** исходное исключение, **и** `RetryError`. Отладка проще.
3. **`current_delay = min(current_delay * backoff, max_delay)`** — защита от экспоненциального взрыва. Без `max_delay` после 10 попыток с `backoff=2` будешь спать 1024 секунды.
4. **Jitter** — `d *= 1 - jitter + random() * jitter`. При `jitter=0.5` задержка гуляет в диапазоне `[50%, 100%]` от расчётной. Это **анти-thundering-herd**: если 100 клиентов одновременно ретраят, они разъедутся по времени, а не ударят синхронно.
5. **Async-версия** — то же самое, только `await asyncio.sleep(current_delay)`. Структура кода почти идентична.

---

### `@cache` — как работает

Три слоя:

```
┌─────────────────────────────────────────┐
│  cache() — фабрика декоратора           │  ← API
├─────────────────────────────────────────┤
│  _LRUCache — хранилище + stats          │  ← логика кэша
├─────────────────────────────────────────┤
│  _Singleflight — дедупликация           │  ← гонки
└─────────────────────────────────────────┘
```

#### `_LRUCache`: LRU + TTL

```python
class _LRUCache:
    def __init__(self, maxsize, ttl):
        self._store: OrderedDict[Any, tuple[float, R]] = OrderedDict()
        self._lock = threading.RLock()
        self._hits = self._misses = self._deduped = 0

    def get(self, key):
        with self._lock:
            if key not in self._store:
                self._misses += 1
                return False, None
            ts, value = self._store[key]
            if self._ttl and time.monotonic() - ts >= self._ttl:
                del self._store[key]
                self._misses += 1
                return False, None
            self._store.move_to_end(key)     # ← LRU: помечаем как «свежий»
            self._hits += 1
            return True, value
```

**Почему `OrderedDict`?**

- Вставка в конец — O(1)
- `move_to_end(key)` — O(1)
- `popitem(last=False)` — O(1) — удаляет **самый старый** (LRU-жертву)

Если бы был обычный `dict`, пришлось бы либо сортировать (O(n log n)), либо вести отдельный порядок.

**LRU vs FIFO**: на каждый hit вызываем `move_to_end` — элемент становится «свежим». Когда кэш переполняется, `popitem(last=False)` удаляет тот, к которому **дольше всего не обращались** (LRU), а не тот, что вставили первым (FIFO).

**TTL**: храним `(timestamp, value)`. На `get()` проверяем `now - ts < ttl`. Если истекло — удаляем и считаем как miss.

**`RLock` вместо `Lock`**: reentrant. Если внутри `with self._lock:` случайно вызовется метод, который тоже берёт этот лок (например, `info()` вызывает `get`), — deadlock'а не будет.

**`peek()`** — метод без побочных эффектов:
```python
def peek(self, key):
    with self._lock:
        if key not in self._store:
            return False, None
        ts, value = self._store[key]
        if self._ttl and time.monotonic() - ts >= self._ttl:
            del self._store[key]
            return False, None
        return True, value
```
Не инкрементит `hits/misses`, не двигает LRU. Используется в singleflight для double-check.

---

### Singleflight — как работает

**Проблема**: 20 потоков одновременно вызывают `slow(1)`. Все 20 видят cache miss (первый ещё не положил результат). Все 20 вычисляют. Итог: 20 API-вызовов вместо 1.

**Решение**: singleflight — «один летит, остальные ждут».

```
Thread 1: miss → acquire(key) → "я первый, compute" → compute() → store → complete → return
Thread 2: miss → acquire(key) → "уже летит, wait" → inflight.wait() → return (same value)
Thread 3: miss → acquire(key) → "уже летит, wait" → inflight.wait() → return (same value)
...
```

#### `_InFlight` — одноразовая ячейка

```python
class _InFlight:
    __slots__ = ("event", "ok", "value")

    def __init__(self):
        self.event = threading.Event()
        self.ok = False
        self.value = None

    def complete(self, value):
        self.ok = True
        self.value = value
        self.event.set()

    def fail(self, exc):
        self.ok = False
        self.value = exc
        self.event.set()

    def wait(self):
        self.event.wait()
        if self.ok:
            return self.value
        raise self.value
```

**Почему `Event`?** Waiter блокируется на `event.wait()` — не крутится в spinlock, не жрёт CPU. Когда компьютер закончил — `event.set()` будит **всех** разом.

**Почему `value` может быть исключением?** Если компьютер упал с `ValueError`, все 19 waiters получают **тот же** `ValueError`. Это правильно: с точки зрения waiters, вызов «упал», и причина та же.

**`__slots__`** — микро-оптимизация: меньше памяти, быстрее атрибуты. На горячем пути.

#### `_Singleflight` — менеджер in-flight

```python
class _Singleflight:
    def __init__(self):
        self._lock = threading.Lock()
        self._inflight: dict[Any, _InFlight] = {}

    def acquire(self, key) -> tuple[bool, _InFlight]:
        with self._lock:
            existing = self._inflight.get(key)
            if existing is not None:
                return False, existing         # уже летит — жди
            new = _InFlight()
            self._inflight[key] = new
            return True, new                   # я первый — считай

    def release(self, key):
        with self._lock:
            self._inflight.pop(key, None)
```

`acquire` — атомарно под локом. `release` — в `finally` всегда.

#### Полный поток sync-версии

```python
def sync_wrapper(*args, **kwargs):
    k = _make_key(args, kwargs)

    hit, value = store.get(k)                   # 1. быстрый путь
    if hit:
        return value

    if sf_sync is None:                         # 2. singleflight=False
        result = func(*args, **kwargs)
        store.put(k, result)
        return result

    computing = _get_thread_computing()         # 3. reentrancy check
    if k in computing:
        return func(*args, **kwargs)            # рекурсия — bypass

    is_computer, inflight = sf_sync.acquire(k)  # 4. acquire
    if not is_computer:
        store.incr_deduped()                    # 5a. waiter
        return inflight.wait()

    try:                                        # 5b. computer
        hit, value = store.peek(k)              # double-check
        if hit:
            store.incr_deduped()
            inflight.complete(value)
            return value

        computing.add(k)
        try:
            result = func(*args, **kwargs)
            store.put(k, result)
            inflight.complete(result)
            return result
        except BaseException as exc:
            inflight.fail(exc)
            raise
        finally:
            computing.discard(k)
    finally:
        sf_sync.release(k)
```

**Пошагово**:

1. **Быстрый путь**: `store.get(k)` — если в кэше, вернуть сразу. Никакого singleflight involvement (это критично для latency hit'ов).
2. **`singleflight=False`**: старая семантика, без дедупликации.
3. **Reentrancy**: если этот же поток уже вычисляет этот же ключ (рекурсивный вызов) — bypass singleflight. **Без этого был бы deadlock**: поток ждёт сам себя на `event.wait()`.
4. **`acquire`**: под локом либо получаем «я первый», либо «кто-то уже летит».
5. **Waiter** (`not is_computer`): инкрементим `deduped`, блокируемся на `inflight.wait()`.
6. **Computer** (`is_computer`): double-check через `peek()` — вдруг кто-то успел положить пока мы ждали `acquire` (узкое окно гонки). Если пусто — вычисляем, `store.put`, `inflight.complete`.
7. **`except BaseException`**: ловим **все** (включая `KeyboardInterrupt`, `SystemExit`) — иначе waiters зависнут на `event.wait()` навсегда. `BaseException` — важно, а не `Exception`.
8. **`finally: release(k)`**: убираем ключ из `_inflight`. Следующий вызов снова пройдёт через `acquire` и, если кэш не заполнен, станет новым computer'ом.

#### Reentrancy через `threading.local()`

```python
_thread_computing = threading.local()

def _get_thread_computing() -> set:
    if not hasattr(_thread_computing, "keys"):
        _thread_computing.keys = set()
    return _thread_computing.keys
```

`threading.local()` — у каждого потока свой «словарь». Thread 1 не видит `computing` Thread 2. Это гарантирует: «рекурсия» детектится **только** если она реально в этом же потоке.

#### Reentrancy в async

Тут сложнее: нельзя использовать `threading.local()`, потому что корутины одной asyncio-задачи могут переключаться между потоками? Нет, **одна** `Task` живёт в одном потоке. Но разные `Task` в одном потоке делят тред.

```python
_async_computing: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

def _get_task_computing() -> set:
    task = asyncio.current_task()
    if task is None:
        return set()
    if task not in _async_computing:
        _async_computing[task] = set()
    return _async_computing[task]
```

**`WeakKeyDictionary`** — ключом `Task`, но слабая ссылка. Когда задача завершилась — запись автоматически собирается GC. **Нет утечки памяти.**

Две `Task`, работающие с одним ключом: Task A видит `computing={k}`, Task B видит `computing=set()` — разные ключи в WeakKeyDictionary. Если B вызывает тот же ключ — попадает в singleflight waiter, как и должно быть.

#### `CacheInfo.deduped`

Добавлено поверх `hits/misses/currsize/maxsize`. Считает **сколько раз мы избежали вычисления**:

- waiter wait → `deduped += 1`
- computer с double-check hit → `deduped += 1`

**Формула**: `реальных вычислений = misses - deduped`.

Пример из теста:
```python
@cache()
def slow(x): ...    # time.sleep(0.05)

# 20 потоков одновременно:
# → computes = 1, deduped = 19, misses = 20, hits = 0, currsize = 1
```

---

### `@memoize_on_disk` — как работает

Хранилище — SQLite в WAL-режиме.

```sql
CREATE TABLE IF NOT EXISTS cache (
    key BLOB PRIMARY KEY,
    value BLOB NOT NULL,
    created_at REAL NOT NULL,
    accessed_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_accessed ON cache(accessed_at);
```

**Схема**:
- `key` — `sha256(pickle(args + kwargs))` → 32 байта, детерминированно
- `value` — `pickle.dumps(result)`
- `created_at` — `time.time()` — для TTL
- `accessed_at` — `time.time()` — для LRU

**Запись**:
```sql
INSERT INTO cache (key, value, created_at, accessed_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(key) DO UPDATE SET
    value=excluded.value,
    created_at=excluded.created_at,
    accessed_at=excluded.accessed_at
```

`ON CONFLICT` — upsert одним запросом. Атомарно на уровне БД.

**LRU**: при переполнении — удаляем самые старые по `accessed_at`:
```sql
DELETE FROM cache WHERE key IN (
    SELECT key FROM cache ORDER BY accessed_at ASC LIMIT ?
)
```

**Почему WAL?**
```python
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA synchronous=NORMAL")
```

WAL (Write-Ahead Logging) — режим, в котором SQLite позволяет **параллельное чтение** и **один writer**. Несколько процессов могут писать одновременно без «database is locked». `synchronous=NORMAL` — компромисс скорость/надёжность (при краше система останется целой, но последние транзакции могут потеряться — приемлемо для кэша).

**Потокобезопасность в процессе**: `RLock` вокруг всех операций с `conn`. `check_same_thread=False` — иначе sqlite откажется работать из чужого потока (а у нас потоки общие).

**Ошибки ключей**:
```python
try:
    return hashlib.sha256(pickle.dumps(raw, protocol=5)).digest()
except (pickle.PicklingError, TypeError) as exc:
    raise CacheKeyError(f"Cannot build disk cache key for {func.__name__}: {exc}") from exc
```

Не-сериализуемое (`lambda`, файл, лок) → понятный `CacheKeyError`. Не просто `pickle.PicklingError` без контекста.

---

### `@rate_limit` — как работает

**Token bucket** — не наивное скользящее окно, а классический алгоритм с ведром токенов.

```python
class _Bucket:
    def __init__(self):
        self.tokens = float(capacity)       # стартуем полные
        self.last = time.monotonic()
        self.lock = threading.Lock()

    def _refill(self):
        now = time.monotonic()
        elapsed = now - self.last
        self.tokens = min(capacity, self.tokens + elapsed * rate)
        self.last = now

    def try_acquire(self) -> tuple[bool, float]:
        with self.lock:
            self._refill()
            if self.tokens >= 1:
                self.tokens -= 1
                return True, 0.0
            wait = (1 - self.tokens) / rate
            return False, wait
```

**Смысл**:
- `capacity` (= `burst`, по умолчанию `calls`) — максимум токенов в ведре
- `rate = calls / period` — скорость пополнения (токенов/сек)
- Каждый вызов тратит 1 токен
- Время льёт токены со скоростью `rate`, но не выше `capacity`

**Пример**: `calls=2, period=0.2` → `capacity=2, rate=10 tokens/s`:

| t | Event | Tokens before | Tokens after | Wait |
|---|---|---|---|---|
| 0.0 | call 1 | 2.0 | 1.0 | 0 |
| 0.0 | call 2 | 1.0 | 0.0 | 0 |
| 0.0 | call 3 | 0.0 | — | 0.1s |
| 0.1 | after sleep | 1.0 | 0.0 | 0 |

**Итого**: 3-й вызов ждёт **0.1s**, а не 0.2s. Это **правильно** для token bucket: burst пропускает пик, потом throttle до refill rate. Наивное скользящее окно ждало бы полные 0.2s — хуже.

**`blocking=False`**:
```python
while True:
    ok, wait = bucket.try_acquire()
    if ok: break
    if not blocking:
        raise RateLimitError(func.__name__, wait)
    time.sleep(wait)
```

Non-blocking — сразу бросает `RateLimitError` с полем `retry_after` (секунды до следующего токена). Вызывающий может сам решить, что делать.

**Async**: `await asyncio.sleep(wait)` вместо `time.sleep(wait)`. Всё остальное идентично.

---

### `@timeout` — как работает

**Async** — просто:
```python
return await asyncio.wait_for(func(*args, **kwargs), timeout=seconds)
```

`asyncio.wait_for` **реально отменяет** корутину через `Task.cancel()`. Ресурсы освобождаются, `finally` внутри функции выполняется.

**Sync** — сложнее, потому что Python **не умеет** force-kill поток:
```python
result_box = {}
exc_box = {}

def target():
    try:
        result_box["value"] = func(*args, **kwargs)
    except BaseException as exc:
        exc_box["exc"] = exc

t = threading.Thread(target=target, daemon=True)
t.start()
t.join(timeout=seconds)
if t.is_alive():
    raise HandyTimeoutError(func.__name__, seconds)
if "exc" in exc_box:
    raise exc_box["exc"]
return result_box["value"]
```

**Что происходит на самом деле**:

1. Запускаем worker-поток с функцией.
2. Главный поток ждёт `t.join(timeout=seconds)`.
3. Если функция уложилась — забираем результат.
4. Если не уложилась — `t.is_alive()` = `True` → бросаем `HandyTimeoutError` **в главном потоке**.
5. **Worker продолжает работать** в фоне (до своего завершения или до смерти процесса).

**`daemon=True`**: если пользователь забудет про worker, при выходе из программы он не заблокирует shutdown. Процесс завершится принудительно.

**Result box / exc box через dict, а не nonlocal** — это деталь. В Python 3 `nonlocal` работает, но `dict` надёжнее: closure становится mutable, нет риска, что компилятор решит «переменная не используется».

**`except BaseException`** — важно. Если функция бросила `KeyboardInterrupt` или `SystemExit`, всё равно надо переложить в `exc_box`, чтобы главный поток получил это, а не «повис».

**`use_thread=False`**: без потока, только «постфактум»:
```python
start = time.perf_counter()
result = func(*args, **kwargs)
if time.perf_counter() - start > seconds:
    raise HandyTimeoutError(func.__name__, seconds)
return result
```

Функция **завершится**, потом проверим. Если хочется «мягкий» таймаут (без накладных расходов на потоки) — это вариант.

---

### `@log_calls` — как работает

```python
logger.log(level, "→ %s(args=%s, kwargs=%s)", ...)
try:
    result = func(*args, **kwargs)
except Exception as exc:
    logger.log(level, "✗ %s raised %s: %s", ...)
    raise
logger.log(level, "← %s returned %s", ...)
return result
```

**Трюк с `%s` и аргументами** — `logger.log(level, fmt, *args)` использует **ленивое форматирование**. Строка собирается **только** если сообщение реально попадёт в лог (уровень подходит). Это важно на горячем пути: если `level=DEBUG`, а в проде лог на `INFO` — форматирование не делается вообще.

**`_trim(value)`**:
```python
def _trim(value: Any) -> str:
    s = repr(value)
    return s if len(s) <= max_arg_len else s[:max_arg_len] + "…"
```

`repr()` может быть огромным (например, DataFrame с 100k строк). `max_arg_len=1000` обрезает. Без этого один лог-вызов может насыпать мегабайты.

**`except Exception`** (а не `BaseException`) — здесь намеренно: `KeyboardInterrupt` и `SystemExit` **не** должны логироваться как «функция упала». Это не «ошибка функции» — это «программа останавливается».

---

### `@deprecated` — как работает

```python
msg = f"{func.__name__} is deprecated"
if since:      msg += f" since {since}"
if removed_in: msg += f" and will be removed in {removed_in}"
if reason:     msg += f" ({reason})"

warnings.warn(msg, DeprecationWarning, stacklevel=stacklevel)
return func(*args, **kwargs)
```

**`stacklevel=2`** — критично. По умолчанию `stacklevel=1` означает «warning указывает на строку внутри wrapper'а». С `2` — «указывает на строку, **которая вызвала** декорированную функцию».

```python
@deprecated(since="0.2")
def old():
    return 1

old()   # ← warning с file:line этой строки
```

Без `stacklevel=2` пользователь видит `decorators.py:456` вместо своего кода — отладка невозможна.

**Не кэшируется**: warning выдаётся на **каждый** вызов. Это правильно: если функцию вызывают в цикле 1000 раз, warning 1000 раз (или сработает фильтр Python по умолчанию — первый раз на строку).

**`warnings.warn` vs `logging.warning`** — `warnings` стандартно понимается:
- `python -W error::DeprecationWarning` → превращает в исключение
- `pytest` показывает warnings
- IDE подсвечивает

---

## Исключения

| Класс | Когда | Атрибуты |
|---|---|---|
| `HandyError` | База | — |
| `RetryError` | `@retry` исчерпал попытки | `.func_name`, `.attempts`, `.last_exc` |
| `RateLimitError` | `@rate_limit(blocking=False)` | `.func_name`, `.retry_after` |
| `HandyTimeoutError` | `@timeout` (подкласс `TimeoutError`) | `.func_name`, `.seconds` |
| `CacheKeyError` | Нельзя построить ключ | — |
| `InvalidArgumentError` | Плохой конфиг (подкласс `ValueError`) | — |

**`HandyTimeoutError` наследует builtin `TimeoutError`** — можно ловить `except TimeoutError:` и не думать про нашу либу.

**`__cause__`** — где применимо, ставится через `raise ... from exc`. Traceback показывает **и** исходную ошибку, **и** обёртку.

---

## Гарантии

- ✅ **Ноль зависимостей** — stdlib
- ✅ **`py.typed`** — PEP 561, типы для потребителей
- ✅ **`ParamSpec`** — сигнатуры сохраняются
- ✅ **Sync + async** — оба режима в каждом декораторе
- ✅ **Thread-safe** — `RLock`, `threading.Event`, token bucket
- ✅ **Multi-process safe** — SQLite WAL
- ✅ **Singleflight** — concurrent misses dedupe
- ✅ **Reentrancy-safe** — рекурсия не дедлочит
- ✅ **Интроспекция** — `__wrapped__`, `__name__`, `__doc__`
- ✅ **61 тест** — sync, async, threads, property

---

## Разработка

```bash
git clone https://github.com/wilhelmwilleyit-cpu/handy-decorators
cd handy-decorators-zmey

python -m venv .venv
source .venv/bin/activate

pip install -e .

# Тесты — без зависимостей
python smoke_tests.py
# → ALL PASSED: 61/61
```

Опционально:

```bash
pip install --default-timeout=300 ruff mypy pytest
ruff check .
mypy handy
```

---

## Документация

**https://handy-decorators.readthedocs.io/**

Локально:

```bash
pip install --default-timeout=300 sphinx

sphinx-build -b html -W --keep-going docs docs/_build/html_strict
python -m http.server 8000 --directory docs/_build/html
# → http://localhost:8000
```

**0 warnings** в strict-режиме.

---

## Структура проекта

```
handy-decorators-zmey/
├── handy/
│   ├── __init__.py           публичные экспорты
│   ├── _utils.py             is_async_callable, humanize_seconds, ensure_hashable
│   ├── decorators.py         все 8 декораторов + внутренние классы
│   ├── exceptions.py         иерархия исключений
│   └── py.typed              PEP 561 marker
├── docs/
│   ├── conf.py               Sphinx config
│   ├── index.rst
│   └── api.rst               autodoc
├── scripts/
│   └── check_docstrings.py   CI проверка
├── smoke_tests.py            61/61 без зависимостей
├── pyproject.toml            hatchling
├── .readthedocs.yaml
├── .github/workflows/ci.yml
└── README.md
```

---

## Лицензия

MIT. См. [LICENSE](LICENSE).