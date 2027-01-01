"""Today's tasks and reminders: one store, one clock (user decisions of 2026-12-22).

A task may carry one reminder time, only when the user asked for it.  Standing
reminders (「每天 23:00 叫我睡觉」) live beside the tasks.  When either is due an
*alert* opens and stays until the user finishes it or snoozes it.  Something
that came due while the program was not running opens as a "missed" alert.
"""
import datetime
import json
import os
import re
import threading

LATE_SECONDS = 90               # later than this counts as missed
SNOOZE_MINUTES = (10, 30, 60)   # the user's choice
STAMP = '%Y-%m-%d %H:%M'
DONE_KEPT = 500


def norm_time(text):
    """7:5 / 07:05 / 7点05 -> HH:MM, or ''."""
    m = re.fullmatch(r'\s*(\d{1,2})\s*[:：点]\s*(\d{1,2})?\s*分?\s*', str(text or ''))
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        return ''
    return '%02d:%02d' % (int(m.group(1)), int(m.group(2) or 0))


def norm_date(text):
    try:
        return datetime.datetime.strptime(str(text or '').strip(), '%Y-%m-%d').strftime('%Y-%m-%d')
    except ValueError:
        return ''


def _parse(stamp):
    try:
        return datetime.datetime.strptime(str(stamp or ''), STAMP)
    except ValueError:
        return None


def last_occurrence(item, now):
    """The latest scheduled moment of a standing reminder that is not in the future."""
    at = norm_time(item.get('time'))
    if not at:
        return None
    hour, minute = map(int, at.split(':'))
    repeat = item.get('repeat') or 'daily'
    if repeat == 'once':
        due = _parse('%s %s' % (item.get('date') or now.strftime('%Y-%m-%d'), at))
        return due if due and due <= now else None
    for back in range(8):
        due = (now - datetime.timedelta(days=back)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if due > now or (repeat == 'weekdays' and due.isoweekday() > 5) or (
                repeat == 'weekly' and due.isoweekday() not in (item.get('days') or [])):
            continue
        return due
    return None


class Planner:
    def __init__(self, folder, now=datetime.datetime.now):
        self.task_file = os.path.join(folder, '任务.json')
        self.reminder_file = os.path.join(folder, '提醒.json')
        self.alert_file = os.path.join(folder, '提醒待处理.json')
        self.now = now
        self.lock = threading.RLock()
        self._serial = 0

    # --- files -----------------------------------------------------------
    def _load(self, path):
        try:
            with open(path, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return []
        except ValueError:
            # Keep an unreadable file for the user instead of writing over it.
            os.replace(path, path + '.损坏')
            return []
        items = data.get('items') if isinstance(data, dict) else data
        return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []

    def _save(self, path, items):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump({'items': items}, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def _new_id(self, prefix):
        self._serial += 1
        return '%s%d%02d' % (prefix, int(self.now().timestamp() * 1000), self._serial % 100)

    def reminders(self):
        with self.lock:
            return self._load(self.reminder_file)

    def save_reminders(self, items):
        with self.lock:
            self._save(self.reminder_file, items)

    # --- standing reminders ----------------------------------------------
    def add_reminder(self, text, at, repeat, days, date):
        now = self.now()
        if repeat == 'once':
            date = norm_date(date)
            if not date:        # no date given: the next time the clock shows it
                today = _parse(now.strftime('%Y-%m-%d ') + at)
                date = (now if today > now else now + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
            if _parse('%s %s' % (date, at)) <= now:
                raise ValueError('这个时间已经过了：%s %s' % (date, at))
        if repeat == 'weekly' and not days:
            raise ValueError('每周提醒要说清是周几')
        item = {'id': self._new_id('r'), 'text': text, 'time': at, 'repeat': repeat, 'days': days,
                'date': date if repeat == 'once' else '', 'voice': True, 'enabled': True,
                'last_fired': '', 'created': now.strftime(STAMP)}
        with self.lock:
            items = self.reminders()
            # Set twice (the model repeats an earlier one while adding the next): keep one.
            same = [r for r in items if r.get('enabled') and all(r.get(k) == item[k] for k in ('text', 'time', 'repeat', 'days', 'date'))]
            if same:
                return same[0]
            self.save_reminders(items + [item])
        return item

    def remove_reminders(self, keep):
        """Drop the reminders for which keep(item) is false; returns how many."""
        with self.lock:
            items = self.reminders()
            kept = [x for x in items if keep(x)]
            self.save_reminders(kept)
            gone = {x.get('id') for x in items} - {x.get('id') for x in kept}
            self._drop_alerts(gone)
            return len(items) - len(kept)

    def change_reminder(self, reminder_id, text='', at='', repeat='', days=None, date=''):
        """Change one reminder in place; what is not given stays as it was."""
        now = self.now()
        with self.lock:
            items = self.reminders()
            item = next((r for r in items if r.get('id') == reminder_id), None)
            if item is None:
                raise ValueError('没找到这条提醒')
            new = dict(item, text=text or item.get('text'), time=at or item.get('time'), repeat=repeat or item.get('repeat') or 'daily',
                       days=days or item.get('days') or [])
            if new['repeat'] == 'weekly' and not new['days']:
                raise ValueError('每周提醒要说清是周几')
            if new['repeat'] == 'once':
                new['date'] = norm_date(date) or item.get('date') or now.strftime('%Y-%m-%d')
                due = _parse('%s %s' % (new['date'], new['time']))
                if due <= now and not date:     # the next time the clock shows it
                    today = _parse(now.strftime('%Y-%m-%d ') + new['time'])
                    new['date'] = (now if today > now else now + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
                elif due <= now:
                    raise ValueError('这个时间已经过了：%s %s' % (new['date'], new['time']))
            else:
                new['date'] = ''
            new.update(enabled=True, last_fired='', created=now.strftime(STAMP))
            self.save_reminders([new if r is item else r for r in items])
            self._drop_alerts({reminder_id})
            return new

    def toggle_reminder(self, reminder_id):
        with self.lock:
            items = self.reminders()
            for item in items:
                if item.get('id') == reminder_id:
                    item['enabled'] = not item.get('enabled', True)
                    # Switching on again must not report the time it was off.
                    item['created'] = self.now().strftime(STAMP)
            self.save_reminders(items)

    # --- tasks -----------------------------------------------------------
    def tasks(self):
        with self.lock:
            return self._load(self.task_file)

    def view(self):
        """What the main screen shows: today's list, then what is dated later."""
        today = self.now().strftime('%Y-%m-%d')
        now_, later = [], []
        for task in self.tasks():
            if task.get('done'):
                if str(task.get('done_at') or '').startswith(today):
                    now_.append(task)
            elif task.get('date', '') > today:
                later.append(task)
            else:
                now_.append(dict(task, left_from=task['date'] if task.get('date', today) < today else ''))
        now_.sort(key=lambda t: bool(t.get('done')))
        later.sort(key=lambda t: t.get('date', ''))
        return {'today': now_, 'later': later}

    def open_tasks(self):
        shown = self.view()
        return [t for t in shown['today'] + shown['later'] if not t.get('done')]

    def _remind_at(self, value, date):
        """'' clears; 'HH:MM' is on the task's own day; a full stamp is taken as is."""
        text = str(value or '').strip()
        if not text:
            return ''
        now = self.now()
        due = _parse(text.replace('T', ' '))
        if due is None:
            at = norm_time(text)
            if not at:
                raise ValueError('提醒时间看不懂：%s。写成 20:00 或 2026-12-22 20:00' % text)
            due = _parse('%s %s' % (max(date, now.strftime('%Y-%m-%d')), at))
        if due <= now:
            raise ValueError('这个提醒时间已经过了：%s' % due.strftime(STAMP))
        return due.strftime(STAMP)

    def add_task(self, text, date='', remind=''):
        text = ' '.join(str(text or '').split())
        if not text:
            raise ValueError('任务内容是空的')
        if date and not norm_date(date):
            raise ValueError('日期看不懂：%s。写成 2026-12-22' % date)
        date = norm_date(date) or self.now().strftime('%Y-%m-%d')
        with self.lock:
            items = self.tasks()
            if any(t.get('text') == text and t.get('date') == date and not t.get('done') for t in items):
                raise ValueError('清单里已经有「%s」了' % text)
            task = {'id': self._new_id('t'), 'text': text, 'date': date, 'done': False, 'done_at': '',
                    'remind_at': self._remind_at(remind, date), 'fired': ''}
            done = [t for t in items if t.get('done')]
            old = {t.get('id') for t in done[:max(0, len(done) - DONE_KEPT)]}
            self._save(self.task_file, [t for t in items if t.get('id') not in old] + [task])
        return task

    def change_task(self, task_id, text=None, date=None, remind=None, done=None):
        with self.lock:
            items = self.tasks()
            task = next((t for t in items if t.get('id') == task_id), None)
            if task is None:
                raise ValueError('没找到这条任务')
            if text is not None:
                text = ' '.join(str(text).split())
                if not text:
                    raise ValueError('任务内容是空的')
                task['text'] = text
            if date is not None:
                if not norm_date(date):
                    raise ValueError('日期看不懂：%s。写成 2026-12-22' % date)
                task['date'] = norm_date(date)
            if remind is not None:
                task['remind_at'], task['fired'] = self._remind_at(remind, task['date']), ''
            if done is not None:
                now = self.now()
                task['done'], task['done_at'] = bool(done), now.strftime(STAMP) if done else ''
                due = _parse(task.get('remind_at'))
                if not done and due and due <= now:
                    task['fired'] = task['remind_at']   # un-ticking must not ring an old reminder
            self._save(self.task_file, items)
            if done or remind is not None:
                self._drop_alerts({task_id})
            elif text is not None:
                alerts = self._load(self.alert_file)
                for alert in alerts:
                    if alert.get('ref') == task_id:
                        alert['text'] = task['text']
                self._save(self.alert_file, alerts)
            return task

    def delete_task(self, task_id):
        with self.lock:
            items = self.tasks()
            kept = [t for t in items if t.get('id') != task_id]
            if len(kept) == len(items):
                raise ValueError('没找到这条任务')
            self._save(self.task_file, kept)
            self._drop_alerts({task_id})

    # --- alerts ----------------------------------------------------------
    def _drop_alerts(self, refs):
        alerts = self._load(self.alert_file)
        kept = [a for a in alerts if a.get('ref') not in refs]
        if len(kept) != len(alerts):
            self._save(self.alert_file, kept)

    def open_alerts(self):
        with self.lock:
            return [a for a in self._load(self.alert_file) if not a.get('until')]

    def tick(self):
        """Open what is due; returns the alerts that opened just now."""
        now = self.now()
        opened = []
        with self.lock:
            alerts = self._load(self.alert_file)

            def open_alert(kind, ref, text, due, voice=True):
                missed = (now - due).total_seconds() > LATE_SECONDS
                alerts[:] = [a for a in alerts if a.get('ref') != ref]
                alert = {'id': self._new_id('a'), 'kind': kind, 'ref': ref, 'text': text,
                         'due': due.strftime(STAMP), 'missed': missed, 'voice': voice and not missed, 'until': ''}
                alerts.append(alert)
                opened.append(alert)

            for alert in list(alerts):
                until = _parse(alert.get('until'))
                if until and until <= now:
                    open_alert(alert.get('kind'), alert.get('ref'), alert.get('text'), until)
            tasks, changed = self._load(self.task_file), False
            for task in tasks:
                due = _parse(task.get('remind_at'))
                if due and due <= now and not task.get('done') and task.get('fired') != task['remind_at']:
                    open_alert('task', task.get('id'), task.get('text'), due)
                    task['fired'], changed = task['remind_at'], True
            reminders, changed_r = self._load(self.reminder_file), False
            for item in reminders:
                due = last_occurrence(item, now) if item.get('enabled', True) else None
                seen = max(str(item.get('last_fired') or ''), str(item.get('created') or ''))
                if due and due.strftime(STAMP) > seen:
                    open_alert('reminder', item.get('id'), item.get('text'), due, item.get('voice', True))
                    item['last_fired'], changed_r = due.strftime(STAMP), True
                    if item.get('repeat') == 'once':
                        item['enabled'] = False
            if opened:
                self._save(self.alert_file, alerts)     # first: a crash repeats an alert, never loses it
            if changed:
                self._save(self.task_file, tasks)
            if changed_r:
                self._save(self.reminder_file, reminders)
        return opened

    def upcoming(self, seconds):
        """Texts that will be spoken within the next seconds, so speech can be ready."""
        now = self.now()
        end = now + datetime.timedelta(seconds=seconds)
        with self.lock:
            out = [t.get('text') for t in self.tasks() if not t.get('done') and now < (_parse(t.get('remind_at')) or now) <= end]
            out += [a.get('text') for a in self._load(self.alert_file) if now < (_parse(a.get('until')) or now) <= end]
            for item in self.reminders():
                due = last_occurrence(item, end) if item.get('enabled', True) and item.get('voice', True) else None
                if due and due > now:
                    out.append(item.get('text'))
        return list(dict.fromkeys(out))

    def answer(self, alert_id, action, minutes=0):
        with self.lock:
            alerts = self._load(self.alert_file)
            alert = next((a for a in alerts if a.get('id') == alert_id), None)
            if alert is None:
                raise ValueError('这条提醒已经处理过了')
            if action == 'snooze':
                if minutes not in SNOOZE_MINUTES:
                    raise ValueError('只能推迟 10、30 或 60 分钟')
                # Minutes are the stamp's unit; round up so 10 never means 9.
                until = self.now() + datetime.timedelta(minutes=minutes, seconds=59)
                alert['until'], alert['missed'] = until.strftime(STAMP), False
                self._save(self.alert_file, alerts)
            elif action == 'done' and alert.get('kind') == 'task':
                self.change_task(alert['ref'], done=True)
            elif action == 'dismiss':
                self._save(self.alert_file, [a for a in alerts if a.get('id') != alert_id])
            else:
                raise ValueError('不认识的操作')
