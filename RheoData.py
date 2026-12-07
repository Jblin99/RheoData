"""Entry point:  python RheoData.py [rheonova_folder | trios_export.txt ...]"""
import sys

import matplotlib
matplotlib.use("QtAgg")
from PySide6.QtWidgets import QApplication

from rheodata.main_window import MainWindow


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("RheoData")
    w = MainWindow(sys.argv[1:])
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
