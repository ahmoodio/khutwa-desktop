"""Prefer PySide6; allow the system PyQt6 installation on CachyOS."""
try:
    from PySide6.QtCore import *
    from PySide6.QtGui import *
    from PySide6.QtWidgets import *
    from PySide6.QtWebEngineCore import *
    from PySide6.QtWebEngineWidgets import *
    from PySide6.QtWebChannel import QWebChannel
    BINDING='PySide6'
except ImportError:
    from PyQt6.QtCore import *
    from PyQt6.QtGui import *
    from PyQt6.QtWidgets import *
    from PyQt6.QtWebEngineCore import *
    from PyQt6.QtWebEngineWidgets import *
    from PyQt6.QtWebChannel import QWebChannel
    from PyQt6.QtCore import pyqtSignal as Signal,pyqtSlot as Slot
    BINDING='PyQt6'
