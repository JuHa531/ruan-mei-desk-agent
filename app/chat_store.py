"""Chat history on disk: one JSON file per conversation (user request of 2026-12-24).

The page used to keep everything in the browser's localStorage.  Rules here:
a file is replaced only by a complete new one, the version before it stays
beside it as .bak, a damaged file is renamed and never overwritten, and a
conversation disappears only when the user deletes it.
"""
import hashlib
import json
import os
import re
import threading
import time
import uuid

_PLAIN_ID = re.compile(r'[a-z0-9][a-z0-9-]{7,63}\Z')


def _dump(value):
    # A title cut in the middle of an emoji is not valid UTF-8 text; escape then.
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    try:
        return text.encode('utf-8')
    except UnicodeEncodeError:
        return json.dumps(value, separators=(',', ':')).encode('ascii')


def _replace(source, target):
    for wait in (0.05, 0.2, 0.5, None):
        try:
            return os.replace(source, target)
        except PermissionError:          # a virus scanner may hold the file for a moment
            if wait is None:
                raise
            time.sleep(wait)


def _within(short, long):
    """Everything said in ``short`` is also in ``long``."""
    if len(short) > len(long):
        return False
    if short == long[:len(short)]:
        return True
    if not short or short[:-1] != long[:len(short) - 1]:
        return False
    # Saved while she was still answering: the last item was finished later.
    last, full = short[-1], long[len(short) - 1]
    return (isinstance(last, dict) and isinstance(full, dict) and last.get('role') == full.get('role') == 'assistant'
            and not last.get('done') and str(full.get('text') or '').startswith(str(last.get('text') or ''))
            and not last.get('tools') and not last.get('sticker'))


class ChatStore:
    def __init__(self, folder):
        self.folder = os.fspath(folder)
        self.lock = threading.RLock()
        self.damaged = []                # told to the page once, see load()
        self.last_created = 0.0

    # --- files --------------------------------------------------------------
    def _path(self, session_id):
        name = session_id if _PLAIN_ID.match(session_id) else 'x' + hashlib.sha1(
            session_id.encode('utf-8', 'surrogatepass')).hexdigest()
        return os.path.join(self.folder, name + '.json')

    @property
    def _deleted_path(self):
        return os.path.join(self.folder, '_已删除.json')

    def _parse(self, path, check):
        """The content, None when there is no file, False when it is damaged."""
        try:
            with open(path, 'rb') as handle:
                data = handle.read()
        except FileNotFoundError:
            return None
        try:
            value = json.loads(data.decode('utf-8'))
        except (ValueError, RecursionError):
            return False
        return value if check(value) else False

    def _read(self, path, check):
        value = self._parse(path, check)
        if value:
            return value
        if value is False:
            stamp = time.strftime('%Y%m%d-%H%M%S')
            aside = '%s.损坏-%s-%s.json' % (path[:-5], stamp, uuid.uuid4().hex[:4])
            _replace(path, aside)
            print('[聊天记录] 文件损坏，已改名保留：%s' % aside)
        backup = self._parse(path + '.bak', check)
        if value is False:
            self.damaged.append({'file': os.path.basename(aside), 'restored': bool(backup)})
        if backup:
            self._write_file(path, _dump(backup))
        return backup or None

    def _write_file(self, path, data):
        temp = '%s.%s.tmp' % (path, uuid.uuid4().hex[:8])
        try:
            with open(temp, 'wb') as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            _replace(temp, path)
        except BaseException:
            try:
                os.remove(temp)
            except OSError:
                pass
            raise

    def _write(self, path, value, check):
        os.makedirs(self.folder, exist_ok=True)
        data = _dump(value)
        if self._read(path, check):      # also moves a damaged file out of the way
            with open(path, 'rb') as handle:
                self._write_file(path + '.bak', handle.read())
        self._write_file(path, data)

    @staticmethod
    def _is_record(value):
        return (isinstance(value, dict) and isinstance(value.get('rev'), int) and isinstance(value.get('session'), dict)
                and isinstance(value['session'].get('id'), str) and isinstance(value['session'].get('items'), list))

    @staticmethod
    def _is_deleted_list(value):
        return isinstance(value, dict) and isinstance(value.get('deleted'), dict)

    def _deleted(self):
        return (self._read(self._deleted_path, self._is_deleted_list) or {'deleted': {}})['deleted']

    # --- what the page asks for -----------------------------------------------
    def load(self):
        """Every conversation, newest first."""
        with self.lock:
            records, unreadable = {}, 0
            names = os.listdir(self.folder) if os.path.isdir(self.folder) else []
            deleted = self._deleted()
            stems = {re.sub(r'\.json(?:\.bak)?$', '', n) for n in names if re.search(r'\.json(?:\.bak)?$', n)}
            for stem in sorted(stems):
                if '.' in stem or stem == '_已删除':          # renamed damaged files, the deletion list
                    continue
                try:
                    record = self._read(os.path.join(self.folder, stem + '.json'), self._is_record)
                except OSError as error:
                    print('[聊天记录] 读不出 %s：%s' % (stem, error))
                    unreadable += 1
                    continue
                if record and record['session']['id'] not in deleted:
                    records[record['session']['id']] = record
            damaged, self.damaged = self.damaged, []
            ordered = sorted(records.values(), key=lambda r: r.get('created') or 0, reverse=True)
            return {'sessions': [{'session': r['session'], 'rev': r['rev']} for r in ordered],
                    'damaged': damaged, 'unreadable': unreadable}

    def _created(self):
        self.last_created = max(time.time(), self.last_created + 0.001)
        return self.last_created

    def _put(self, session, old=None):
        record = {'version': 1, 'rev': (old['rev'] if old else 0) + 1, 'created': old.get('created') if old else self._created(),
                  'saved_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'session': session}
        self._write(self._path(session['id']), record, self._is_record)
        return record

    def save(self, session, rev=0, migrate=False):
        """Store one conversation.  ``rev`` is the version the page started from.

        A page that is behind (a second window) never overwrites what the other
        one wrote: its version is kept as a separate conversation.
        """
        if not isinstance(session, dict) or not isinstance(session.get('id'), str) or not session['id'].strip() \
                or not isinstance(session.get('items'), list):
            raise ValueError('会话格式不对')
        with self.lock:
            deleted = self._deleted()
            if session['id'] in deleted:
                if migrate:
                    return {'state': 'deleted', 'id': session['id'], 'rev': 0}
                # Deleted in one window while he went on talking in another.
                return self._copy(session, uuid.uuid4().hex, '', None)
            old = self._read(self._path(session['id']), self._is_record)
            if not old:
                return self._saved('saved', self._put(session))
            if old['session'] == session:
                return self._saved('same', old)
            if not migrate and rev == old['rev']:
                return self._saved('saved', self._put(session, old))
            if _within(session['items'], old['session']['items']):
                return dict(self._saved('contained', old), session=old['session'])
            if not migrate and _within(old['session']['items'], session['items']):
                return self._saved('saved', self._put(session, old))
            if not migrate:
                return self._copy(session, uuid.uuid4().hex, '（另一个窗口）', old)
            # The same old record always gets the same new id, so that an
            # interrupted move can simply be run again.
            new_id = '%s-%s' % (session['id'][:48], hashlib.sha1(_dump(session)).hexdigest()[:10])
            if new_id in deleted:
                return {'state': 'deleted', 'id': new_id, 'rev': 0}
            known = self._read(self._path(new_id), self._is_record)
            return self._saved('copied', known) if known else self._copy(session, new_id, '（旧记录）', None)

    def _copy(self, session, new_id, mark, old):
        title = str(session.get('title') or '')
        copy = dict(session, id=new_id, title=title if title.endswith(mark) else title + mark)
        out = self._saved('copied', self._put(copy))
        if old:
            out['other'] = {'session': old['session'], 'rev': old['rev']}
        return out

    @staticmethod
    def _saved(state, record):
        return {'state': state, 'id': record['session']['id'], 'title': record['session'].get('title'), 'rev': record['rev']}

    def delete(self, session_id):
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError('缺少会话编号')
        with self.lock:
            deleted = dict(self._deleted())
            deleted[session_id] = time.strftime('%Y-%m-%d %H:%M:%S')
            # The list first: if this stops half way, the rest stays hidden.
            self._write(self._deleted_path, {'deleted': deleted}, self._is_deleted_list)
            for path in (self._path(session_id), self._path(session_id) + '.bak'):
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
            return {'state': 'deleted', 'id': session_id}
