"""Read-only JSONL observer. Original bytes and checkpoints commit together."""
import base64
import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path


CATEGORIES = ('user', 'commentary', 'final_answer', 'assistant', 'reasoning',
              'tool', 'context', 'lifecycle', 'other', 'invalid')
DEFAULT_TYPES = ('user', 'commentary', 'final_answer')


def text_content(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ''
    return '\n'.join(c.get('text', '') if isinstance(c.get('text'), str)
                     else '[附件：' + str(c.get('type', '未知')) + ']'
                     for c in content if isinstance(c, dict))


def normalize(record):
    """A projection only; never alter or discard the original record."""
    p = record.get('payload')
    p = p if isinstance(p, dict) else {}
    meta = p.get('internal_chat_message_metadata_passthrough') or {}
    meta = meta if isinstance(meta, dict) else {}
    outer, kind = record.get('type', 'unknown'), p.get('type', '')
    item = p.get('item', {}) if kind == 'item_completed' else p
    item = item if isinstance(item, dict) else {}
    it = item.get('type', '')
    phase = item.get('phase')
    result = dict(category='other', text='', phase=phase, item_id=item.get('id'),
                  turn_id=p.get('turn_id') or meta.get('turn_id'),
                  representation=outer + ':' + str(kind), event_type=outer + (':' + str(kind) if kind else ''))
    if kind == 'item_completed':
        result['event_type'] += ':' + str(it)
    role = item.get('role')
    if it in ('message', 'UserMessage', 'AgentMessage'):
        role = 'user' if it == 'UserMessage' else 'assistant' if it == 'AgentMessage' else role
        content = item.get('content', [])
        result['text'] = text_content(content)
        if role == 'user':
            # New logs explicitly distinguish user content from harness/AGENTS injections.
            provenance = meta.get('content_item_metadata', [])
            kinds = meta.get('content_item_kinds', [])
            if isinstance(content, list) and (provenance or kinds):
                submitted = [c for i, c in enumerate(content)
                             if (i < len(provenance) and (provenance[i].get('provenance') or {}).get('type') == 'user')
                             or (i < len(kinds) and kinds[i].startswith('user.'))]
                result['category'] = 'user' if submitted else 'context'
                if submitted:
                    result['text'] = text_content(submitted)
            else:
                injected = result['text'].lstrip().startswith((
                    '# AGENTS.md instructions', '<environment_context>', '<permissions instructions>',
                    '<INSTRUCTIONS>', '<user_instructions>', '<system-reminder>', '<external_codex_apps_',
                    '<turn_aborted>', '<collaboration_mode>'))
                result['category'] = 'context' if injected else 'user'
        elif role == 'assistant':
            result['category'] = phase if phase in ('commentary', 'final_answer') else 'assistant'
        else:
            result['category'] = 'context'
    elif kind in ('user_message', 'agent_message', 'agent_reasoning') and outer == 'event_msg':
        result['text'] = p.get('message', p.get('text', ''))
        result['category'] = {'user_message': 'user', 'agent_message': phase if phase in DEFAULT_TYPES else 'assistant',
                              'agent_reasoning': 'reasoning'}[kind]
    elif it in ('reasoning', 'Reasoning'):
        result['category'] = 'reasoning'
        result['text'] = text_content(item.get('summary', [])) or '\n'.join(item.get('summary_text', []))
        # encrypted_content is retained in raw bytes, never interpreted or displayed as reasoning.
    elif it in ('function_call', 'custom_tool_call', 'function_call_output', 'custom_tool_call_output',
                'CommandExecution', 'McpToolCall', 'WebSearch', 'FileChange'):
        result['category'] = 'tool'
        value = item.get('output', item.get('aggregated_output', item.get('input', item.get('arguments', item.get('command', '')))))
        result['text'] = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    elif outer in ('session_meta', 'turn_context', 'world_state', 'compacted') or role in ('developer', 'system'):
        result['category'] = 'context'
    elif kind in ('task_started', 'task_complete', 'turn_aborted'):
        result['category'] = 'lifecycle'
    if not isinstance(result['text'], str):
        result['text'] = json.dumps(result['text'], ensure_ascii=False)
    return result


def load_config(path=None):
    if path and Path(path).exists():
        config = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    elif path:
        raise ValueError('Codex 数据源配置不存在：' + str(path))
    else:
        config = {'sources': [{'id': 'windows', 'label': 'Windows 本机',
                              'path': str(Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'sessions')}]}
    sources = config.get('sources', [])
    if not isinstance(sources, list) or any(not all(isinstance(s.get(k), str) and s[k] for k in ('id', 'label', 'path')) for s in sources):
        raise ValueError('sources 需要 id、label、path 字符串')
    if len({s['id'] for s in sources}) != len(sources):
        raise ValueError('数据源 id 不能重复')
    interval = config.get('interval_seconds', 30)
    if not isinstance(interval, (int, float)) or not 1 <= interval <= 3600:
        raise ValueError('interval_seconds 须为 1–3600')
    return config


class CodexObserver:
    def __init__(self, database, config):
        self.path, self.config = Path(database), config
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.interval = config.get('interval_seconds', 30)
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name='codex-observer', daemon=True)
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS sources (
                    id TEXT PRIMARY KEY, label TEXT, path TEXT, checked_at REAL, success_at REAL,
                    error TEXT, duration_ms REAL, cpu_ms REAL, bytes_read INTEGER DEFAULT 0,
                    records_read INTEGER DEFAULT 0, pending_bytes INTEGER DEFAULT 0, files_found INTEGER DEFAULT 0);
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY, source_id TEXT, path TEXT, identity TEXT,
                    generation INTEGER DEFAULT 0, offset INTEGER DEFAULT 0, line INTEGER DEFAULT 0,
                    state TEXT DEFAULT '{}', session_id TEXT, project TEXT, origin TEXT,
                    title TEXT, latest REAL, error TEXT, UNIQUE(source_id,path));
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, file_id INTEGER, generation INTEGER, line INTEGER, byte_offset INTEGER,
                    collected_at REAL, timestamp TEXT, sort_at REAL, turn_id TEXT, turn_basis TEXT,
                    event_type TEXT, category TEXT, phase TEXT, item_id TEXT, representation TEXT,
                    fingerprint TEXT, group_id INTEGER, revision INTEGER, preview TEXT, text_length INTEGER, raw BLOB,
                    UNIQUE(file_id,generation,byte_offset));
                CREATE INDEX IF NOT EXISTS event_order ON events(file_id,sort_at,id);
                CREATE INDEX IF NOT EXISTS event_filter ON events(file_id,category,sort_at,id);
                CREATE INDEX IF NOT EXISTS event_duplicate ON events(file_id,fingerprint,id);
                CREATE INDEX IF NOT EXISTS event_item ON events(file_id,item_id,id);
                CREATE INDEX IF NOT EXISTS event_group ON events(group_id,representation);
                CREATE INDEX IF NOT EXISTS event_line ON events(file_id,generation,line);
            ''')
            for source in config['sources']:
                existing = db.execute('SELECT path FROM sources WHERE id=?', (source['id'],)).fetchone()
                source_path = str(Path(source['path']).expanduser().absolute())
                if existing and existing['path'] != source_path:
                    raise ValueError('更换路径时请使用新的 source id，避免混合来源')
                db.execute('INSERT INTO sources(id,label,path) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label',
                           (source['id'], source['label'], source_path))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(15)

    def run(self):
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                self.collect()
            except Exception:
                logging.exception('Codex 采集失败')
            self.stop_event.wait(max(0, self.interval - (time.monotonic() - started)))

    def collect(self):
        # Keep a connection open across batches so closing each transaction connection
        # does not force SQLite to checkpoint the entire WAL repeatedly.
        with self.connect() as anchor:
            anchor.execute('PRAGMA journal_mode=WAL')
            self._collect_sources()

    def _collect_sources(self):
        for source in self.config['sources']:
            if self.stop_event.is_set():
                break
            start, cpu = time.perf_counter(), time.thread_time()
            total_bytes = total_records = pending = found = 0
            errors = []
            try:
                root = Path(source['path']).expanduser().absolute()
                if not root.is_dir():
                    raise OSError('目录不存在或不可访问：' + str(root))
                paths = []
                def walk_error(exc):
                    errors.append(str(exc))
                for folder, _, names in os.walk(root, onerror=walk_error):
                    for name in names:
                        if name.endswith('.jsonl'):
                            p = Path(folder) / name
                            try:
                                paths.append((p, p.stat()))
                            except OSError as exc:
                                errors.append(str(exc))
                found = len(paths)
                # Existing caught-up logs go first, then historical backlog newest first.
                with self.connect() as db:
                    known = {r['path']: dict(r) for r in db.execute('SELECT path,offset,identity,error FROM files WHERE source_id=?', (source['id'],))}
                paths.sort(key=lambda v: (0 if 0 < v[1].st_size-known.get(str(v[0]), {}).get('offset',0) < 1024*1024 else 1, -v[1].st_mtime))
                for path, stat in paths:
                    if self.stop_event.is_set():
                        break
                    try:
                        # Bounded work per source per cycle; a single complete line may exceed the budget.
                        budget = max(0, 32*1024*1024 - total_bytes)
                        prior = known.get(str(path), {})
                        unchanged = prior.get('identity') == str((stat.st_dev,stat.st_ino)) and prior.get('offset') == stat.st_size
                        if unchanged and not prior.get('error'):
                            continue
                        if not budget:
                            pending += max(0,stat.st_size-prior.get('offset',0))
                            continue
                        read, count, remaining = self._read_file(source['id'], path, stat, min(budget, 8*1024*1024))
                        total_bytes += read
                        total_records += count
                        pending += remaining
                    except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
                        errors.append(str(path) + ': ' + str(exc))
                        with self.connect() as db:
                            db.execute('UPDATE files SET error=? WHERE source_id=? AND path=?', (str(exc), source['id'], str(path)))
            except OSError as exc:
                errors.append(str(exc))
            if self.stop_event.is_set():
                return
            with self.connect() as db:
                db.execute('''UPDATE sources SET checked_at=?,success_at=CASE WHEN ? IS NULL THEN ? ELSE success_at END,
                              error=?,duration_ms=?,cpu_ms=?,bytes_read=?,records_read=?,pending_bytes=?,files_found=? WHERE id=?''',
                           (time.time(), '\n'.join(errors) or None, time.time(), '\n'.join(errors) or None,
                            (time.perf_counter()-start)*1000, (time.thread_time()-cpu)*1000,
                            total_bytes, total_records, pending, found, source['id']))

    def _read_file(self, source, path, stat, budget):
        identity = str((stat.st_dev, stat.st_ino))
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO files(source_id,path,identity) VALUES(?,?,?)', (source, str(path), identity))
            file = dict(db.execute('SELECT * FROM files WHERE source_id=? AND path=?', (source, str(path))).fetchone())
        if file['identity'] != identity or stat.st_size < file['offset']:
            file.update(offset=0, line=0, state='{}', generation=file['generation']+1, identity=identity)
        state = json.loads(file['state'])
        read = count = 0
        if stat.st_size == file['offset']:
            with self.connect() as db:
                db.execute('UPDATE files SET error=NULL WHERE id=?', (file['id'],))
            return 0, 0, 0
        if not budget:
            return 0, 0, max(0, stat.st_size-file['offset'])
        with path.open('rb') as stream:
            stream.seek(file['offset'])
            while read < budget and stream.tell() < stat.st_size and not self.stop_event.is_set():
                with self.connect() as db:
                    for _ in range(200):
                        if read >= budget or stream.tell() >= stat.st_size or self.stop_event.is_set():
                            break
                        offset = stream.tell()
                        raw = stream.readline(stat.st_size-offset)
                        read += len(raw)
                        if not raw.endswith(b'\n'):
                            # Offset stays before the partial line. Retry only this tail next cycle.
                            break
                        file['line'] += 1
                        self._insert(db, file, state, raw, offset)
                        file['offset'] = stream.tell()
                        count += 1
                    db.execute('''UPDATE files SET identity=?,generation=?,offset=?,line=?,state=?,session_id=?,
                                  project=?,origin=?,title=?,latest=?,error=NULL WHERE id=?''',
                               (identity,file['generation'],file['offset'],file['line'],json.dumps(state),
                                file.get('session_id'),file.get('project'),file.get('origin'),file.get('title'),
                                state.get('sort_at'),file['id']))
        return read, count, max(0, stat.st_size-file['offset'])

    def _insert(self, db, file, state, raw, offset):
        timestamp = None
        try:
            record = json.loads(raw)
            if not isinstance(record, dict):
                raise ValueError('JSON 顶层不是对象')
            n = normalize(record)
            timestamp = record.get('timestamp')
        except (ValueError, TypeError, AttributeError) as exc:
            record = {}
            n = dict(category='invalid',event_type='invalid',text=str(exc),turn_id=None,phase=None,item_id=None,representation='invalid')
        p = record.get('payload') or {}
        p = p if isinstance(p, dict) else {}
        # Forks can embed the parent's session_meta later in the same log.
        if record.get('type') == 'session_meta' and not file.get('session_id'):
            file['session_id'] = p.get('id') or p.get('session_id')
            file['project'], file['origin'] = p.get('cwd'), p.get('source') if isinstance(p.get('source'), str) else json.dumps(p.get('source'))
        if record.get('type') == 'turn_context' or p.get('type') == 'task_started':
            state['turn_id'] = p.get('turn_id')
        turn = n.get('turn_id') or state.get('turn_id')
        basis = 'explicit' if n.get('turn_id') else 'context' if turn else 'unknown'
        try:
            when = datetime.fromisoformat(str(timestamp).replace('Z','+00:00'))
            if when.tzinfo is not None:
                state['sort_at'] = when.timestamp()
        except ValueError:
            pass
        sort_at = state.get('sort_at', 0)
        fingerprint = None
        group = None
        if n['category'] in (*DEFAULT_TYPES, 'assistant', 'reasoning'):
            # Pair different representations once each; repeated same-text user submissions remain distinct.
            family = 'assistant' if n['category'] in ('assistant','commentary','final_answer') else n['category']
            fingerprint = hashlib.sha256(json.dumps([turn, family, n['text']], ensure_ascii=False).encode()).hexdigest()
            peers = db.execute('''SELECT id,group_id,item_id FROM events INDEXED BY event_line WHERE file_id=? AND generation=? AND
                                 ((item_id IS NOT NULL AND item_id=?) OR fingerprint=?) AND line>? ORDER BY id DESC LIMIT 20''',
                               (file['id'],file['generation'],n.get('item_id'),fingerprint,file['line']-60)).fetchall()
            for peer in peers:
                candidate = peer['group_id'] or peer['id']
                if (n.get('item_id') and n['item_id'] == peer['item_id']) or not db.execute('SELECT 1 FROM events WHERE (id=? OR group_id=?) AND representation=? LIMIT 1',
                                  (candidate,candidate,n['representation'])).fetchone():
                    group = candidate
                    break
        inserted = db.execute('''INSERT INTO events(file_id,generation,line,byte_offset,collected_at,timestamp,sort_at,turn_id,
                      turn_basis,event_type,category,phase,item_id,representation,fingerprint,group_id,preview,text_length,raw)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                   (file['id'],file['generation'],file['line'],offset,time.time(),str(timestamp) if timestamp is not None else None,
                    sort_at,turn,basis,n['event_type'],n['category'],n.get('phase'),n.get('item_id'),n['representation'],fingerprint,
                    group,n['text'][:4000],len(n['text']),raw))
        db.execute('UPDATE events SET revision=? WHERE id=?',(inserted.lastrowid,inserted.lastrowid))
        if group and n.get('phase') in ('commentary','final_answer'):
            db.execute('UPDATE events SET category=?,phase=?,revision=? WHERE id=? AND phase IS NULL',
                       (n['category'],n['phase'],inserted.lastrowid,group))
        if n['category'] == 'user' and not file.get('title'):
            file['title'] = n['text'][:100]
        if p.get('type') in ('task_complete','turn_aborted') and (not p.get('turn_id') or p.get('turn_id') == state.get('turn_id')):
            state['turn_id'] = None

    def status(self):
        with self.connect() as db:
            sources = []
            for source in self.config['sources']:
                row = dict(db.execute('SELECT * FROM sources WHERE id=?', (source['id'],)).fetchone())
                row['stored_bytes'] = db.execute('SELECT COALESCE(SUM(offset),0) FROM files WHERE source_id=?', (source['id'],)).fetchone()[0]
                sources.append(row)
            return {'interval_seconds': self.interval, 'sources': sources}

    def threads(self, source='', project='', before=''):
        where, args = ['session_id IS NOT NULL'], []
        for key,value in [('source_id',source),('project',project)]:
            if value:
                where.append(key+'=?'); args.append(value)
        if before:
            pair = json.loads(base64.urlsafe_b64decode(before).decode())
            if not isinstance(pair,list) or len(pair)!=2:
                raise ValueError('无效线程分页位置')
            where.append('(COALESCE(latest,0),id)<(?,?)'); args.extend(pair)
        with self.connect() as db:
            rows = [dict(r) for r in db.execute('SELECT id,source_id,session_id,project,origin,title,latest,error FROM files WHERE '+
                    ' AND '.join(where)+' ORDER BY COALESCE(latest,0) DESC,id DESC LIMIT 101',args)]
            projects = [dict(r) for r in db.execute('SELECT source_id,project,COUNT(*) AS threads FROM files WHERE session_id IS NOT NULL GROUP BY source_id,project')]
        cursor = base64.urlsafe_b64encode(json.dumps([rows[99]['latest'] or 0,rows[99]['id']]).encode()).decode() if len(rows)>100 else None
        return {'items':rows[:100], 'next_before':cursor, 'projects':projects}

    def events(self, file_id, types=None, raw=False, cursor=None, after=0):
        where, args = ['file_id=?'], [file_id]
        if not raw:
            where.append('group_id IS NULL')
            if types:
                if any(t not in CATEGORIES for t in types):
                    raise ValueError('未知过滤分类')
                where.append('category IN ('+','.join('?' for _ in types)+')'); args.extend(types)
        if cursor:
            pair = json.loads(base64.urlsafe_b64decode(cursor).decode())
            if not isinstance(pair,list) or len(pair)!=2 or not isinstance(pair[0],(int,float)) or not isinstance(pair[1],int):
                raise ValueError('无效分页位置')
            where.append('(sort_at,id)<(?,?)');args.extend(pair)
        if after:
            where.append('revision>?'); args.append(after)
        order = 'revision ASC' if after else 'sort_at DESC,id DESC'
        with self.connect() as db:
            rows = [dict(r) for r in db.execute('''SELECT id,revision,generation,line,byte_offset,collected_at,timestamp,sort_at,turn_id,turn_basis,
                       event_type,category,phase,item_id,group_id,preview,text_length FROM events WHERE '''+
                       ' AND '.join(where)+' ORDER BY '+order+' LIMIT 51',args)]
            watermark = db.execute('SELECT COALESCE(MAX(id),0) FROM events WHERE file_id=?',(file_id,)).fetchone()[0]
        page = rows[:50]
        next_cursor = base64.urlsafe_b64encode(json.dumps([page[-1]['sort_at'],page[-1]['id']]).encode()).decode() if len(rows)>50 and not after else None
        return {'items':sorted(page,key=lambda r:(r['sort_at'],r['id'])), 'next_cursor':next_cursor,
                'watermark':page[-1]['revision'] if after and len(rows)>50 else watermark, 'has_more_new':bool(after and len(rows)>50)}

    def detail(self, event_id, kind='raw', offset=0):
        if kind not in ('raw', 'text') or offset < 0:
            raise ValueError('kind 须为 raw 或 text，offset 须为非负整数')
        with self.connect() as db:
            row = db.execute('SELECT e.*,f.path,f.source_id,f.session_id FROM events e JOIN files f ON f.id=e.file_id WHERE e.id=?',(event_id,)).fetchone()
        if row is None:
            raise ValueError('事件不存在')
        result = dict(row)
        raw = result.pop('raw')
        try:
            result['raw_text'] = raw.decode('utf-8')
        except UnicodeDecodeError:
            result['raw_text'] = raw.decode('utf-8',errors='replace')
            result['raw_base64'] = base64.b64encode(raw).decode()
        try:
            result['text'] = normalize(json.loads(raw))['text']
        except (ValueError,TypeError,AttributeError):
            result['text'] = result['preview']
        content = result.pop('raw_text') if kind == 'raw' else result['text']
        result.pop('text', None)
        result.pop('raw_text', None)
        result.pop('raw_base64', None)
        result['content'] = content[offset:offset+16000]
        result['next_offset'] = offset+16000 if offset+16000 < len(content) else None
        return result
