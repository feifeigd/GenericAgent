"""Windows CLI installer contracts; real entry points run only with -WhatIf."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


PROJECT_DIR = Path(__file__).resolve().parents[1]
CLI_DIR = PROJECT_DIR / 'src' / 'ga_cli'
VENV_PYTHON = PROJECT_DIR / '.venv' / 'Scripts' / 'python.exe'


def powershell_literal(value):
    if value is None:
        return '$null'
    return "'" + value.replace("'", "''") + "'"


@unittest.skipUnless(sys.platform == 'win32', 'Windows launch/install scripts')
class UserPathTests(unittest.TestCase):
    def run_powershell(self, command, env=None):
        result = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive',
             '-ExecutionPolicy', 'Bypass', '-Command',
             "$ErrorActionPreference = 'Stop'; " + command],
            cwd=PROJECT_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout.strip()

    def updated_path(self, current, target, env=None):
        installer = CLI_DIR / 'ga-cli-install.ps1'
        self.assertTrue(installer.is_file(), str(installer))
        command = (
            '. ' + powershell_literal(str(installer)) + '; '
            '$updated = Get-UpdatedUserPath -CurrentPath '
            + powershell_literal(current) + ' -TargetDirectory '
            + powershell_literal(target) + '; '
            'ConvertTo-Json -Compress -InputObject $updated'
        )
        # JSON also detects unintended output from dot-sourcing the installer.
        return json.loads(self.run_powershell(command, env=env))

    def test_dot_source_only_defines_functions(self):
        installer = CLI_DIR / 'ga-cli-install.ps1'
        self.assertTrue(installer.is_file(), str(installer))
        command = (
            '$output = @(. ' + powershell_literal(str(installer)) + '); '
            '$functions = @('
            "(Get-Command Get-UpdatedUserPath -CommandType Function).Name, "
            '(Get-Command Install-GaUserPath -CommandType Function).Name); '
            '[pscustomobject]@{OutputCount=$output.Count; Functions=$functions} '
            '| ConvertTo-Json -Compress'
        )
        data = json.loads(self.run_powershell(command))
        self.assertEqual(data['OutputCount'], 0)
        self.assertEqual(data['Functions'], ['Get-UpdatedUserPath', 'Install-GaUserPath'])

    def test_null_and_empty_path(self):
        target = r'C:\Program Files\Generic Agent\src\ga_cli'
        for current in (None, ''):
            with self.subTest(current=current):
                self.assertEqual(self.updated_path(current, target), target)

    def test_append_preserves_variables_spaces_and_existing_entries(self):
        current = r'%USERPROFILE%\My Tools;C:\Program Files\Other App'
        target = r'D:\Generic Agent\src\ga_cli'
        self.assertEqual(self.updated_path(current, target), current + ';' + target)

    def test_substring_is_not_a_duplicate(self):
        target = r'C:\Tools\ga'
        for current in (r'C:\Tools\ga-extra', r'C:\Tools\ga\bin', r'C:\Tools'):
            with self.subTest(current=current):
                self.assertEqual(self.updated_path(current, target), current + ';' + target)

    def test_duplicate_comparison_preserves_original_path(self):
        target = r'C:\Program Files\Generic Agent\src\ga_cli'
        equivalents = (
            target,
            target.upper(),
            target + '\\',
            target + '/',
            '"' + target + '"',
            '"' + target.upper() + '\\"',
        )
        for entry in equivalents:
            current = r'C:\Before;' + entry + r';%USERPROFILE%\After'
            with self.subTest(entry=entry):
                self.assertEqual(self.updated_path(current, target), current)

    def test_target_normalization_also_detects_existing_entry(self):
        current = r'C:\Before;C:\Tools\ga;C:\After'
        for target in ('c:\\TOOLS\\GA\\', '"c:\\TOOLS\\GA\\"'):
            with self.subTest(target=target):
                self.assertEqual(self.updated_path(current, target), current)

    def test_environment_variable_duplicate_preserves_unexpanded_value(self):
        env = {**os.environ, 'GA_INSTALL_TEST_ROOT': r'C:\Path With Spaces'}
        current = r'C:\Before;"%GA_INSTALL_TEST_ROOT%\src\ga_cli\";C:\After'
        target = r'c:\path with spaces\src\GA_CLI'
        self.assertEqual(self.updated_path(current, target, env=env), current)

    def test_environment_variable_in_target_is_compared_expanded(self):
        env = {**os.environ, 'GA_INSTALL_TEST_ROOT': r'C:\Path With Spaces'}
        current = r'C:\Before;C:\Path With Spaces\src\ga_cli'
        self.assertEqual(
            self.updated_path(current, r'%GA_INSTALL_TEST_ROOT%\src\ga_cli', env=env),
            current,
        )


@unittest.skipUnless(sys.platform == 'win32', 'Windows launch/install scripts')
class CmdLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory(
            prefix='ga install tests ', dir=PROJECT_DIR / 'tests',
        )
        self.addCleanup(self.temporary_directory.cleanup)
        self.temp = Path(self.temporary_directory.name)
        self.other_cwd = self.temp / 'unrelated working directory'
        self.other_cwd.mkdir()
        self.stub_dir = self.temp / 'stub modules'
        self.stub_dir.mkdir()
        (self.stub_dir / 'ga_cli.py').write_text(
            'import json, os, sys\n'
            'print(json.dumps({"argv": sys.argv, "cwd": os.getcwd(), '
            '"executable": sys.executable}))\n'
            'sys.exit(7)\n',
            encoding='utf-8',
        )
        self.env = {
            **os.environ,
            'PYTHONPATH': str(self.stub_dir),
            'PYTHONIOENCODING': 'utf-8',
        }

    def run_cmd(self, script, args=(), env=None):
        comspec = os.environ.get('COMSPEC', r'C:\Windows\System32\cmd.exe')
        # cmd.exe needs outer quotes around a command whose executable is quoted.
        command = ('"' + comspec + '" /d /c ""' + str(script) + '" '
                   + subprocess.list2cmdline(list(args)) + '"')
        return subprocess.run(
            command,
            cwd=self.other_cwd,
            env=self.env if env is None else env,
            capture_output=True,
            input='\n',
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=30,
        )

    def assert_real_launcher(self, name):
        launcher = CLI_DIR / name
        self.assertTrue(launcher.is_file(), str(launcher))
        self.assertTrue(VENV_PYTHON.is_file(), 'Project .venv Python is required')
        args = ['list', '--example', 'argument with spaces', str(self.temp / 'path with spaces')]
        self.env['GA_TEST_LITERAL_ARGUMENT'] = '%GA_TEST_DOUBLE_EXPAND%'
        self.env['GA_TEST_DOUBLE_EXPAND'] = 'must not replace the literal argument'
        # cmd expands the indirection once before entering the launcher. A CALL
        # in a compatibility alias would incorrectly expand the value again.
        result = self.run_cmd(launcher, args + ['%GA_TEST_LITERAL_ARGUMENT%'])
        args.append('%GA_TEST_DOUBLE_EXPAND%')
        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['argv'][1:], args)
        self.assertEqual(Path(data['argv'][0]).resolve(), (self.stub_dir / 'ga_cli.py').resolve())
        self.assertEqual(Path(data['cwd']).resolve(), self.other_cwd.resolve())
        self.assertEqual(
            os.path.normcase(os.path.abspath(data['executable'])),
            os.path.normcase(str(VENV_PYTHON.resolve())),
        )

    def test_ga_cmd_forwards_arguments_cwd_python_and_exit_code(self):
        self.assert_real_launcher('ga.cmd')

    def test_compatibility_alias_forwards_arguments_cwd_python_and_exit_code(self):
        self.assert_real_launcher('ga_cli.cmd')

    def test_missing_venv_fails_without_system_python_or_uv(self):
        source = CLI_DIR / 'ga.cmd'
        self.assertTrue(source.is_file(), str(source))
        copied_cli = self.temp / 'project with spaces' / 'src' / 'ga_cli'
        copied_cli.mkdir(parents=True)
        launcher = copied_cli / 'ga.cmd'
        shutil.copyfile(source, launcher)
        # These traps make an accidental fallback observable without running tools.
        traps = self.temp / 'fallback traps'
        traps.mkdir()
        marker = self.temp / 'unexpected fallback.txt'
        for name in ('python.cmd', 'python3.cmd', 'uv.cmd'):
            (traps / name).write_text(
                '@echo off\n>"' + str(marker) + '" echo called\nexit /b 0\n',
                encoding='ascii',
            )
        env = {**self.env, 'PATH': str(traps), 'PATHEXT': '.COM;.EXE;.BAT;.CMD'}
        result = self.run_cmd(launcher, ['argument with spaces'], env=env)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(result.returncode, 7, 'System Python ran the stub module')
        self.assertFalse(marker.exists(), 'Missing .venv invoked Python or uv fallback')
        self.assertNotIn('"executable":', result.stdout)

    def test_install_cmd_calls_adjacent_powershell_script(self):
        source = CLI_DIR / 'ga-cli-install.cmd'
        self.assertTrue(source.is_file(), str(source))
        copied_cli = self.temp / 'installer with spaces'
        copied_cli.mkdir()
        launcher = copied_cli / source.name
        shutil.copyfile(source, launcher)
        # Never execute the real installer: its adjacent PS1 is replaced in a
        # temporary directory with a harmless probe, which cannot touch PATH.
        (copied_cli / 'ga-cli-install.ps1').write_text(
            'param([string]$TargetDirectory, [switch]$WhatIf)\n'
            '[pscustomobject]@{target=$TargetDirectory; preview=$WhatIf.IsPresent} '
            '| ConvertTo-Json -Compress\nexit 13\n',
            encoding='utf-8',
        )
        result = self.run_cmd(launcher, ['-WhatIf'])
        self.assertEqual(result.returncode, 13, result.stdout + result.stderr)
        data = json.loads(result.stdout.splitlines()[0])
        self.assertEqual(Path(data['target']).resolve(), copied_cli.resolve())
        self.assertTrue(data['preview'])


@unittest.skipUnless(sys.platform == 'win32', 'Windows launch/install scripts')
class InstallerPreviewTests(unittest.TestCase):
    def assert_preview(self, result):
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn(str(CLI_DIR), output)
        self.assertIn('HKCU\\Environment\\Path', output)
        self.assertNotIn('Cancelled.', output)

    def test_real_powershell_file_entry_resolves_default_directory(self):
        # Unlike dot-sourcing, -File exercises script parameter binding on PS 5.1.
        # NonInteractive also prevents confirmation if preview regresses.
        result = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive',
             '-ExecutionPolicy', 'Bypass', '-File',
             str(CLI_DIR / 'ga-cli-install.ps1'), '-WhatIf'],
            cwd=PROJECT_DIR / 'tests',
            capture_output=True, text=True, errors='replace', timeout=30,
        )
        self.assert_preview(result)

    def test_real_cmd_entry_forwards_directory_and_preview(self):
        comspec = os.environ.get('COMSPEC', r'C:\Windows\System32\cmd.exe')
        command = ('"' + comspec + '" /d /c ""'
                   + str(CLI_DIR / 'ga-cli-install.cmd') + '" -WhatIf"')
        result = subprocess.run(
            command, cwd=PROJECT_DIR / 'tests', capture_output=True,
            # If preview is accidentally lost, decline installation, never accept it.
            input='n\n\n', text=True, errors='replace', timeout=30,
        )
        self.assert_preview(result)


if __name__ == '__main__':
    unittest.main()
