"""Entry point: python -m annotator"""
import sys

from PySide6 import QtCore, QtWidgets

from .window import MainWindow


def main():
    # Identify the app before QApplication exists, so Qt's AppDataLocation (where the
    # label library lives) resolves to <org>/<app> rather than the interpreter's name.
    QtCore.QCoreApplication.setOrganizationName("BAGL")
    QtCore.QCoreApplication.setApplicationName("CI Phase Annotator")
    app = QtWidgets.QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
