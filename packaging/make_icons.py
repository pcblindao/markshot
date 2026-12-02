"""Gera logo.png e logo.ico a partir de assets/logo.svg (usa Qt, sem Pillow)."""
import os, sys
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
app = QGuiApplication(sys.argv)
r = QSvgRenderer(os.path.join(root, "logo.svg"))
for size, name in ((512, "logo.png"), (256, "logo-256.png"), (48, "logo-48.png")):
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img); r.render(p); p.end()
    img.save(os.path.join(root, name))
img = QImage(256, 256, QImage.Format_ARGB32); img.fill(Qt.transparent)
p = QPainter(img); r.render(p); p.end()
print("ico:", img.save(os.path.join(root, "logo.ico"), "ICO"))
