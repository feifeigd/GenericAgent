"""Ensure the dispatcher does not parse or reorder a child command's arguments."""

import argparse
import contextlib
import io
import os
import sys
import unittest
from unittest.mock import patch

from ga_cli import cli


class CommandArgumentTests(unittest.TestCase):
    def test_child_arguments_are_forwarded_in_original_order(self):
        cases = [
            [],
            ['--task', 'temp'],
            ['--task=temp'],
            ['--task', 'directory with spaces'],
            ['first', '--task', 'temp', 'last'],
            ['--flag', '--key', 'one', '--key', 'two', '-n', '-3'],
            ['--help'],
            ['--version'],
            ['-v'],
            ['--', '--literal', 'value'],
        ]
        for extra in cases:
            with self.subTest(extra=extra):
                with patch.object(sys, 'argv', ['ga', 'cli', *extra]):
                    with patch.object(cli, 'launch_frontend', return_value=7) as launch:
                        self.assertEqual(cli.main(), 7)
                launch.assert_called_once_with(cli.COMMANDS['cli']['cmd'], args=extra)

    def test_actual_launcher_builds_valid_task_option(self):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['ga', 'cli', '--task', 'temp']):
            with patch.object(cli.subprocess, 'Popen') as popen:
                popen.return_value.wait.return_value = 0
                with contextlib.redirect_stdout(output):
                    self.assertEqual(cli.main(), 0)
        command = popen.call_args.args[0]
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(
            os.path.normpath(command[1]),
            os.path.join(cli.PROJECT_DIR, 'src', 'agentmain.py'),
        )
        self.assertEqual(command[2:], ['--task', 'temp'])
        child_parser = argparse.ArgumentParser()
        child_parser.add_argument('--task')
        self.assertEqual(child_parser.parse_args(command[2:]).task, 'temp')
        self.assertEqual(popen.call_args.kwargs, {'cwd': cli.PROJECT_DIR})

    def test_global_version_remains_local(self):
        for flag in ('-v', '--version'):
            with self.subTest(flag=flag):
                output = io.StringIO()
                with patch.object(sys, 'argv', ['ga', flag]):
                    with patch.object(cli, 'launch_frontend') as launch:
                        with contextlib.redirect_stdout(output):
                            cli.main()
                launch.assert_not_called()
                self.assertIn('GenericAgent v0.1.0', output.getvalue())

    def test_global_help_remains_local(self):
        with patch.object(sys, 'argv', ['ga', '--help']):
            with patch.object(cli, 'launch_frontend') as launch:
                with contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit) as raised:
                        cli.main()
        self.assertEqual(raised.exception.code, 0)
        launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
