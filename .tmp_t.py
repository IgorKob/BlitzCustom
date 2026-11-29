import pathlib, sys, os
ROOT = pathlib.Path(r"C:\Users\Компьютер\Desktop\OpenCodd\LoadingScreenChanges")
sys.path.insert(0, str(ROOT))
import utils
tmp = ROOT / ".tmp-data"; tmp.mkdir(exist_ok=True); utils._data_dir_cache = tmp
utils.setup_logging()
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from ui import theme
from ui.controller import AppController
from ui.window import MainWindow
app = QApplication(sys.argv)
app.setStyleSheet(theme.app_stylesheet())
controller = AppController(); controller.detect = lambda: None
window = MainWindow(controller, "0.6", classic=True)
window.showMaximized(); window.navigate("settings"); QTest.qWait(300)
page = window.pages["settings"]
print("кнопка проверки:", page.check_button.text())
controller.settings.set("game_exe", r"C:\Games\Tanks_Blitz\tanksblitz.exe")
page.exe_edit.setText(controller.settings.get("game_exe"))
page._check_launch()
QTest.qWait(1500)
print("результат:", page.check_result.text())
os._exit(0)
