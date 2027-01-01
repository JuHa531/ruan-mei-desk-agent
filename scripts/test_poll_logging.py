"""Routine page polling stays out of the log; failures and real actions stay in."""
import io
import sys
import unittest
from http import HTTPStatus
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import agent_server


class PollLoggingTests(unittest.TestCase):
    def logged(self, method, path, code):
        handler = agent_server.Handler.__new__(agent_server.Handler)
        handler.command, handler.path = method, path
        handler.requestline = '%s %s HTTP/1.1' % (method, path)
        handler.client_address = ('127.0.0.1', 1)
        with mock.patch('sys.stderr', new_callable=io.StringIO) as out:
            handler.log_request(code)
        return out.getvalue()

    def test_successful_polls_are_quiet(self):
        for path in ('/api/status', '/api/tasks?x=1', '/api/reminders', '/api/taste'):
            self.assertEqual(self.logged('GET', path, HTTPStatus.OK), '')

    def test_failures_and_actions_are_logged(self):
        self.assertIn('500', self.logged('GET', '/api/status', 500))
        self.assertIn('/api/tasks', self.logged('POST', '/api/tasks', 200))
        self.assertIn('/api/permissions', self.logged('GET', '/api/permissions', 200))


if __name__ == '__main__':
    unittest.main()
