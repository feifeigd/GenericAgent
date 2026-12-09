import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from ga_cli import cli


PROJECT_DIR = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def test_package_import_without_preloaded_importlib_util(self):
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import ga_cli; "
            "assert ga_cli._spec is not None; "
            "assert ga_cli._spec.name == '_ga_root'; "
            "assert ga_cli._spec.loader is not None"
        )
        result = subprocess.run(
            [sys.executable, '-S', '-c', script, str(PROJECT_DIR / 'src')],
            cwd=PROJECT_DIR, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_gui_uses_active_python(self):
        self.assertEqual(cli.COMMANDS['gui']['cmd'][0], sys.executable)

    def test_launcher_supports_gbk_and_returns_child_exit_code(self):
        output = io.BytesIO()
        stream = io.TextIOWrapper(output, encoding='gbk')
        original_cwd = os.getcwd()
        with patch.object(cli.subprocess, 'Popen') as popen:
            popen.return_value.wait.return_value = 7
            with patch.object(sys, 'stdout', stream):
                result = cli.launch_frontend(
                    [sys.executable, '{FRONTENDS}/qtapp.py'], ['--example']
                )
        self.assertEqual(result, 7)
        self.assertEqual(os.getcwd(), original_cwd)
        popen.assert_called_once_with(
            [sys.executable, os.path.join(cli.PROJECT_DIR, 'frontends') + '/qtapp.py', '--example'],
            cwd=cli.PROJECT_DIR,
        )
        self.assertIn('Starting:', output.getvalue().decode('gbk'))

    def test_main_returns_frontend_exit_code(self):
        with patch.object(sys, 'argv', ['ga', 'gui']):
            with patch.object(cli, 'launch_frontend', return_value=9):
                self.assertEqual(cli.main(), 9)

    def test_module_entrypoint(self):
        result = subprocess.run(
            [sys.executable, '-m', 'ga_cli', '--version'],
            cwd=PROJECT_DIR, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'GenericAgent v0.1.0', result.stdout)


class GuiTests(unittest.TestCase):
    def test_window_constructs_and_closing_it_exits_main(self):
        # Run the real Qt event loop without opening a desktop window.
        script = '''
from unittest.mock import patch
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from agentmain import GenericAgent
from frontends.qtapp import ChatPanel, main

original_exec = QApplication.exec

def smoke_exec(self):
    panels = [w for w in self.topLevelWidgets() if isinstance(w, ChatPanel)]
    assert len(panels) == 1
    assert isinstance(panels[0].agent, GenericAgent)
    assert panels[0].isVisible()
    # isVisible() alone also passes for a fully transparent, empty window.
    panel = panels[0]
    assert panel.layout().count() == 1
    surface = panel.layout().itemAt(0).widget()
    assert surface.objectName() == 'chatSurface'
    titlebar = surface.layout().itemAt(0).widget()
    assert titlebar.height() == 48
    image = panel.grab().toImage()
    center = image.pixelColor(image.width() // 2, image.height() // 2)
    assert center.alpha() == 255, center.getRgb()
    assert center.name() == '#18181b', center.name()
    assert self.quitOnLastWindowClosed()
    QTimer.singleShot(0, panels[0].close)
    return original_exec()

with patch.object(QApplication, 'exec', smoke_exec):
    main()
'''
        result = subprocess.run(
            [sys.executable, '-c', script],
            cwd=PROJECT_DIR,
            env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'},
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_titlebar_drag_and_buttons(self):
        script = '''
from unittest.mock import Mock, patch
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest, QSignalSpy
from PySide6.QtWidgets import QApplication, QLabel
from agentmain import GenericAgent
from frontends.qtapp import ChatPanel

app = QApplication([])
panel = ChatPanel(GenericAgent())
panel.show()
app.processEvents()
bar = panel._titlebar
left = Qt.MouseButton.LeftButton
none = Qt.MouseButton.NoButton

def send(kind, global_pos, button, buttons):
    local = bar.mapFromGlobal(global_pos)
    event = QMouseEvent(kind, QPointF(local), QPointF(global_pos), button, buttons,
                        Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(bar, event)

handle = Mock()
with patch.object(panel, 'windowHandle', return_value=handle):
    # Supported platforms should delegate moving to the window manager.
    handle.startSystemMove.return_value = True
    start = bar.mapToGlobal(QPoint(200, 20))
    send(QEvent.Type.MouseButtonPress, start, left, left)
    handle.startSystemMove.assert_called_once_with()
    assert panel._drag_pos is None
    send(QEvent.Type.MouseButtonRelease, start, left, none)

    # Platforms without native support must still move by the pointer delta.
    handle.startSystemMove.return_value = False
    origin = panel.pos()
    delta = QPoint(70, 45)
    send(QEvent.Type.MouseButtonPress, start, left, left)
    send(QEvent.Type.MouseMove, start + delta, none, left)
    assert panel.pos() == origin + delta, (panel.pos(), origin)
    send(QEvent.Type.MouseButtonRelease, start + delta, left, none)
    assert panel._drag_pos is None
    send(QEvent.Type.MouseMove, start + delta * 2, none, none)
    assert panel.pos() == origin + delta

    handle.startSystemMove.reset_mock()
    QTest.mouseClick(bar, Qt.MouseButton.RightButton, pos=QPoint(200, 20))
    handle.startSystemMove.assert_not_called()

    # Title text must not intercept dragging; buttons must remain clickable.
    title = bar.findChild(QLabel)
    assert title.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    spy = QSignalSpy(panel._search_btn.clicked)
    QTest.mouseClick(panel._search_btn, left)
    assert spy.count() == 1
    handle.startSystemMove.assert_not_called()
panel.close()
'''
        result = subprocess.run(
            [sys.executable, '-c', script], cwd=PROJECT_DIR,
            env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'},
            capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
