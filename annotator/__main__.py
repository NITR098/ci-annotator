"""Entry point: python -m annotator"""
import sys

from PySide6 import QtWidgets

from .window import Annotator


def main():
    app = QtWidgets.QApplication(sys.argv)
    w = Annotator()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
