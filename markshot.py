#!/usr/bin/env python3
"""Markshot - captura de região para Windows e Linux.

Roda em segundo plano (ícone na bandeja). Ao acionar o atalho (padrão: Print Screen),
a tela congela, você arrasta para escolher a região e, ao soltar, o print vai
direto para a área de transferência e é salvo em Imagens/Screenshots.

Uso:
  markshot                 inicia em segundo plano (bandeja)
  markshot --capture       pede ao Markshot em execução para capturar
  markshot --capture --edit  captura abrindo o editor de anotações
  markshot --settings      abre as configurações
  markshot --quit          encerra o Markshot em execução
"""
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import (QCoreApplication, QEventLoop, QObject, QPoint, QPointF,
                            QRect, QRectF, QSettings, QStandardPaths, Qt, QTimer,
                            Signal, Slot)
from PySide6.QtGui import (QAction, QColor, QCursor, QGuiApplication, QIcon, QImage,
                           QKeySequence, QPainter, QPen, QPixmap, QPolygonF)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPushButton, QSystemTrayIcon, QTabWidget,
                               QVBoxLayout, QWidget)

APP = "Markshot"
IS_WIN = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")
IS_WAYLAND = IS_LINUX and bool(os.environ.get("WAYLAND_DISPLAY"))
IS_GNOME = IS_LINUX and "gnome" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower()

DEFAULTS = {"hk_capture": "Print", "hk_edit": "Ctrl+Print", "folder": "",
            "save_file": True, "notify": True, "autostart": False}
COLORS = [("Vermelho", "#ee2e2e"), ("Amarelo", "#ffcc00"),
          ("Verde", "#1ab34d"), ("Azul", "#2666f2")]


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for p in (os.path.join(base, "assets", name), os.path.join(base, name)):
        if os.path.exists(p):
            return p
    return os.path.join(base, "assets", name)


def settings():
    return QSettings(APP, APP)


def get(key):
    v = settings().value(key, DEFAULTS[key])
    if isinstance(DEFAULTS[key], bool):
        return v in (True, "true", "1", 1)
    return v


def screenshots_dir():
    folder = get("folder")
    if not folder:
        pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home())
        folder = os.path.join(pics, "Screenshots")
    os.makedirs(folder, exist_ok=True)
    return folder


def self_command():
    """Comando que reabre este mesmo app (usado nos atalhos e no autostart)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return f'"{sys.executable}" "{os.path.abspath(__file__)}"'


# ---------------------------------------------------------------- captura ----
def portal_app_id():
    """Id com que o xdg-desktop-portal reconhece este processo (vem do escopo systemd,
    ex.: app-gnome-markshot-1234.scope -> "markshot"). Mesma regra do xdg-desktop-portal."""
    try:
        with open("/proc/self/cgroup") as f:
            unit = f.read().strip().splitlines()[-1].rsplit("/", 1)[-1]
    except (OSError, IndexError):
        return ""
    if not unit.startswith("app-"):
        return ""
    m = (re.match(r"^app-(?:[A-Za-z0-9]+-)?(.+?)(?:-[A-Za-z0-9]*)(?:\.scope|\.slice)$", unit)
         or re.match(r"^app-(?:[A-Za-z0-9]+-)?(.+?)(?:@[A-Za-z0-9]*)?(?:\.service|\.slice)$", unit))
    if not m:
        return ""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda x: chr(int(x.group(1), 16)), m.group(1))


def grant_screenshot_permission():
    """GNOME só faz captura silenciosa (interactive=False) para apps autorizados na
    PermissionStore; sem autorização ele tenta abrir um diálogo que falha e nega (código 2).
    Autoriza o id atual deste processo e o id padrão "markshot"."""
    from PySide6.QtDBus import QDBusConnection, QDBusMessage
    bus = QDBusConnection.sessionBus()
    for app_id in {"markshot", portal_app_id()}:
        msg = QDBusMessage.createMethodCall(
            "org.freedesktop.impl.portal.PermissionStore",
            "/org/freedesktop/impl/portal/PermissionStore",
            "org.freedesktop.impl.portal.PermissionStore", "SetPermission")
        msg.setArguments(["screenshot", True, "screenshot", app_id, ["yes"]])
        bus.call(msg)


_permission_granted = False


def portal_grab():
    """Wayland: pede a captura ao xdg-desktop-portal (via QtDBus)."""
    global _permission_granted
    if not _permission_granted:
        grant_screenshot_permission()
        _permission_granted = True
    pix = _portal_request()
    if pix is None:                    # permissão pode ter sido apagada: autoriza e tenta de novo
        grant_screenshot_permission()
        pix = _portal_request()
    return pix


def _portal_request():
    from PySide6.QtDBus import QDBusConnection, QDBusMessage
    bus = QDBusConnection.sessionBus()
    sender = bus.baseService().lstrip(":").replace(".", "_")
    token = "mk%d" % int(time.time() * 1000)
    path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
    loop, out = QEventLoop(), {}

    class Rx(QObject):
        @Slot("uint", "QVariantMap")
        def resp(self, code, res):
            out["code"], out["res"] = code, dict(res)
            loop.quit()

    rx = Rx()
    bus.connect("org.freedesktop.portal.Desktop", path, "org.freedesktop.portal.Request",
                "Response", rx, "1resp(uint,QVariantMap)")
    msg = QDBusMessage.createMethodCall("org.freedesktop.portal.Desktop",
                                        "/org/freedesktop/portal/desktop",
                                        "org.freedesktop.portal.Screenshot", "Screenshot")
    msg.setArguments(["", {"handle_token": token, "interactive": False}])
    bus.call(msg)
    QTimer.singleShot(30000, loop.quit)
    loop.exec()
    if out.get("code") != 0:
        return None
    file = urllib.parse.unquote(urllib.parse.urlparse(out["res"]["uri"]).path)
    pix = QPixmap(file)
    try:
        os.remove(file)  # o portal grava o arquivo em Imagens; não queremos o duplicado
    except OSError:
        pass
    return pix if not pix.isNull() else None


def grab_screen():
    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    pix = portal_grab() if IS_WAYLAND else screen.grabWindow(0)
    return pix, screen


# --------------------------------------------------------------- overlay -----
class Overlay(QWidget):
    done = Signal()

    def __init__(self, pix, screen, edit, on_result, auto_sel=None):
        super().__init__()
        self.pix, self.edit, self.on_result = pix, edit, on_result
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.setScreen(screen)
        self.sel = None            # QRect em coordenadas do widget
        self.shapes, self.cur = [], None
        self.tool, self.color = "select", QColor(COLORS[0][1])
        self.start = None
        self.moving = False
        self.bar = self.build_bar() if edit else None
        self.auto_sel = auto_sel
        self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.activateWindow()
        self.setFocus()
        if auto_sel:  # usado pelo --selftest
            QTimer.singleShot(400, self.run_selftest)

    # ---- barra de ferramentas (modo editor)
    def build_bar(self):
        bar = QWidget(self)
        bar.setStyleSheet("QWidget{background:#222;color:#fff;border-radius:8px}"
                          "QPushButton{padding:6px 10px;border:0;background:#333}"
                          "QPushButton:checked{background:#6366f1}")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(6, 6, 6, 6)
        self.tool_btns = {}
        for key, label in (("select", "Seleção"), ("pen", "Caneta"),
                           ("rect", "Retângulo"), ("arrow", "Seta")):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(key == "select")
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            lay.addWidget(b)
            self.tool_btns[key] = b
        self.color_btn = QPushButton("Cor: " + COLORS[0][0])
        self.color_btn.clicked.connect(self.next_color)
        lay.addWidget(self.color_btn)
        for label, fn in (("Desfazer", self.undo), ("Copiar", self.finish),
                          ("Cancelar", self.cancel)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            lay.addWidget(b)
        bar.hide()
        return bar

    def set_tool(self, k):
        self.tool = k
        for kk, b in self.tool_btns.items():
            b.setChecked(kk == k)

    def next_color(self):
        names = [c[1] for c in COLORS]
        i = (names.index(self.color.name()) + 1) % len(COLORS) if self.color.name() in names else 0
        self.color = QColor(COLORS[i][1])
        self.color_btn.setText("Cor: " + COLORS[i][0])

    def undo(self):
        if self.shapes:
            self.shapes.pop()
            self.update()

    def place_bar(self):
        if not self.bar or not self.sel:
            return
        self.bar.adjustSize()
        x = min(max(self.sel.left(), 8), self.width() - self.bar.width() - 8)
        y = self.sel.bottom() + 10
        if y + self.bar.height() > self.height():
            y = self.sel.top() - self.bar.height() - 10
        self.bar.move(x, max(y, 8))
        self.bar.show()

    # ---- desenho
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(self.rect(), self.pix)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90 if not self.sel else 0))
        if self.sel:
            dim = QColor(0, 0, 0, 130)
            r, s = self.rect(), self.sel
            p.fillRect(QRect(0, 0, r.width(), s.top()), dim)
            p.fillRect(QRect(0, s.bottom() + 1, r.width(), r.height() - s.bottom() - 1), dim)
            p.fillRect(QRect(0, s.top(), s.left(), s.height()), dim)
            p.fillRect(QRect(s.right() + 1, s.top(), r.width() - s.right() - 1, s.height()), dim)
            p.save()
            p.setClipRect(self.sel)
            for sh in self.shapes + ([self.cur] if self.cur else []):
                draw_shape(p, sh, 4)
            p.restore()
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.drawRect(self.sel)
            p.setPen(QColor("#ffffff"))
            k = self.pix.width() / max(self.width(), 1)
            p.drawText(self.sel.left(), max(self.sel.top() - 6, 12),
                       f"{round(self.sel.width() * k)} × {round(self.sel.height() * k)}")

    # ---- mouse / teclado
    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            return self.cancel()
        self.start = e.position().toPoint()
        if self.edit and self.sel and self.tool != "select" and self.sel.contains(self.start):
            self.cur = (self.tool, self.color, [QPointF(e.position())])
        else:
            self.moving = bool(self.sel and self.tool == "select" and self.sel.contains(self.start))
            self.sel_before = QRect(self.sel) if self.sel else None
            if self.bar:
                self.bar.hide()

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        pos = e.position().toPoint()
        pos.setX(min(max(pos.x(), 0), self.width() - 1))
        pos.setY(min(max(pos.y(), 0), self.height() - 1))
        if self.cur:
            kind, col, pts = self.cur
            if kind == "pen":
                pts.append(QPointF(pos))
            else:
                self.cur = (kind, col, [pts[0], QPointF(pos)])
        elif self.moving and self.sel_before:
            d = pos - self.start
            r = QRect(self.sel_before)
            r.translate(d)
            r.moveLeft(min(max(r.left(), 0), self.width() - r.width()))
            r.moveTop(min(max(r.top(), 0), self.height() - r.height()))
            self.sel = r
        else:
            self.sel = QRect(self.start, pos).normalized()
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.start is None:
            return
        self.start = None
        if self.cur:
            self.shapes.append(self.cur)
            self.cur = None
            return self.update()
        if self.sel and (self.sel.width() < 4 or self.sel.height() < 4):
            self.sel = None
            return self.update()
        if self.sel and not self.edit:
            return self.finish()      # modo padrão: soltou, tirou o print
        self.place_bar()
        self.update()

    def keyPressEvent(self, e):
        ctrl = e.modifiers() & Qt.ControlModifier
        if e.key() == Qt.Key_Escape:
            self.cancel()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter) or (ctrl and e.key() == Qt.Key_C):
            self.finish()
        elif ctrl and e.key() == Qt.Key_Z:
            self.undo()

    # ---- resultado
    def cancel(self):
        self.close()
        self.done.emit()

    def finish(self):
        if not self.sel:
            return
        k = self.pix.width() / self.width()
        img = self.pix.toImage().convertToFormat(QImage.Format_ARGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(k, k)
        for sh in self.shapes:
            draw_shape(p, sh, 4)
        p.end()
        crop = QRect(round(self.sel.x() * k), round(self.sel.y() * k),
                     round(self.sel.width() * k), round(self.sel.height() * k))
        result = img.copy(crop)
        # Wayland só aceita mudar a área de transferência enquanto o app tem uma janela
        # com foco: copiar ANTES de fechar o overlay, senão a cópia é ignorada.
        QGuiApplication.clipboard().setImage(result)
        QGuiApplication.processEvents()
        self.close()
        self.on_result(result)
        self.done.emit()

    def run_selftest(self):
        self.sel = QRect(*self.auto_sel)
        self.finish()


def draw_shape(p, shape, width):
    kind, color, pts = shape
    pen = QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind == "pen" and len(pts) > 1:
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a, b)
    elif kind == "rect" and len(pts) > 1:
        p.drawRect(QRectF(pts[0], pts[-1]).normalized())
    elif kind == "arrow" and len(pts) > 1:
        a, b = pts[0], pts[-1]
        p.drawLine(a, b)
        ang = math.atan2(b.y() - a.y(), b.x() - a.x())
        for d in (2.6, -2.6):
            p.drawLine(b, QPointF(b.x() + 20 * math.cos(ang + d), b.y() + 20 * math.sin(ang + d)))


# ---------------------------------------------------------------- atalhos ----
def key_to_vk(name):
    if name.lower() == "print":
        return 0x2C
    if re.fullmatch(r"F([1-9]|1\d|2[0-4])", name, re.I):
        return 0x70 + int(name[1:]) - 1
    if len(name) == 1 and name.isalnum():
        return ord(name.upper())
    return None


class WinHotkeys(QObject):
    """Atalhos globais no Windows via RegisterHotKey (thread própria)."""
    pressed = Signal(str)

    def __init__(self):
        super().__init__()
        self.thread = None
        self.tid = None

    def register(self, mapping):
        import ctypes
        from ctypes import wintypes
        self.stop()
        user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        items = {}
        errors = []
        for i, (action, seq) in enumerate(mapping.items(), 1):
            if not seq:
                continue
            parts = seq.split("+")
            mods = 0x4000  # MOD_NOREPEAT
            for m in parts[:-1]:
                mods |= {"Alt": 1, "Ctrl": 2, "Shift": 4, "Meta": 8}.get(m, 0)
            vk = key_to_vk(parts[-1])
            if vk is None:
                errors.append(f"{seq}: tecla não suportada")
                continue
            items[i] = (action, mods, vk, seq)
        ready = threading.Event()

        def run():
            self.tid = k32.GetCurrentThreadId()
            for i, (_a, mods, vk, seq) in items.items():
                if not user32.RegisterHotKey(None, i, mods, vk):
                    errors.append(f"{seq}: já em uso por outro programa")
            ready.set()
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312 and msg.wParam in items:
                    self.pressed.emit(items[msg.wParam][0])
            for i in items:
                user32.UnregisterHotKey(None, i)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2)
        return errors

    def stop(self):
        if self.thread and self.tid:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)
            self.thread.join(1)
        self.thread = self.tid = None


GNOME_KB = "org.gnome.settings-daemon.plugins.media-keys"
GNOME_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/markshot-%s/"


def to_gnome_accel(seq):
    parts = seq.split("+")
    mods = "".join({"Ctrl": "<Control>", "Shift": "<Shift>", "Alt": "<Alt>",
                    "Meta": "<Super>"}.get(m, "") for m in parts[:-1])
    key = parts[-1]
    return mods + (key.lower() if len(key) == 1 else key)


def gsettings(*args):
    return subprocess.run(["gsettings", *args], capture_output=True, text=True)


def apply_gnome(mapping):
    """GNOME/Wayland não permite grab global: registramos atalhos do próprio sistema."""
    import ast
    cur = gsettings("get", GNOME_KB, "custom-keybindings").stdout.strip()
    paths = [x for x in (ast.literal_eval(cur.replace("@as ", "")) if cur else [])]
    cmds = {"capture": "--capture", "edit": "--capture --edit"}
    names = {"capture": "Markshot", "edit": "Markshot (editor)"}
    errors = []
    for action, seq in mapping.items():
        path = GNOME_PATH % action
        schema = f"org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:{path}"
        if not seq:
            if path in paths:
                paths.remove(path)
            continue
        if path not in paths:
            paths.append(path)
        command = f"{self_command()} {cmds[action]}"
        quoted = "'" + command.replace("\\", "\\\\").replace("'", "\\'") + "'"
        for key, value in (("name", f"'{names[action]}'"), ("command", quoted),
                           ("binding", f"'{to_gnome_accel(seq)}'")):
            r = gsettings("set", schema, key, value)
            if r.returncode:
                errors.append(f"{seq}: {r.stderr.strip()}")
    gsettings("set", GNOME_KB, "custom-keybindings", str(paths))
    # o Print padrão do GNOME abre a captura do sistema; liberamos a tecla para o Markshot
    shell = "org.gnome.shell.keybindings"
    for key in ("show-screenshot-ui",):
        now = gsettings("get", shell, key).stdout.strip()
        wanted = any(s.lower() == "print" for s in mapping.values() if s)
        if wanted and "Print" in now and "'Print'" in now:
            settings().setValue("gnome_orig_" + key, now)
            gsettings("set", shell, key, "[]")
        elif not wanted and settings().value("gnome_orig_" + key):
            gsettings("set", shell, key, settings().value("gnome_orig_" + key))
            settings().remove("gnome_orig_" + key)
    return errors


# ------------------------------------------------------------- autostart -----
def set_autostart(on):
    if IS_WIN:
        reg = QSettings(r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run",
                        QSettings.NativeFormat)
        if on:
            reg.setValue(APP, self_command())
        else:
            reg.remove(APP)
    elif IS_LINUX:
        f = Path.home() / ".config" / "autostart" / "markshot.desktop"
        if on:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("[Desktop Entry]\nType=Application\nName=Markshot\n"
                         f"Exec={self_command()}\nIcon=markshot\nX-GNOME-Autostart-enabled=true\n")
        elif f.exists():
            f.unlink()


# ---------------------------------------------------------- configurações ----
class SettingsWindow(QWidget):
    def __init__(self, daemon):
        super().__init__()
        self.daemon = daemon
        self.setWindowTitle("Markshot - Configurações")
        self.setWindowIcon(QIcon(resource("logo.png")))
        self.resize(480, 320)
        tabs = QTabWidget()

        # aba atalhos
        t1 = QWidget()
        f = QFormLayout(t1)
        self.k_capture = QKeySequenceEdit(QKeySequence(get("hk_capture")))
        self.k_edit = QKeySequenceEdit(QKeySequence(get("hk_edit")))
        for k in (self.k_capture, self.k_edit):
            k.setMaximumSequenceLength(1)
        f.addRow("Capturar região:", self.k_capture)
        f.addRow("Capturar com editor:", self.k_edit)
        note = QLabel(self.shortcut_note())
        note.setWordWrap(True)
        f.addRow(note)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        f.addRow(self.status)
        tabs.addTab(t1, "Atalhos")

        # aba geral
        t2 = QWidget()
        g = QFormLayout(t2)
        self.folder = QLineEdit(get("folder") or screenshots_dir())
        pick = QPushButton("Escolher…")
        pick.clicked.connect(self.pick_folder)
        row = QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(pick)
        g.addRow("Pasta dos prints:", row)
        self.c_save = QCheckBox("Salvar arquivo PNG (além de copiar)")
        self.c_save.setChecked(get("save_file"))
        self.c_notify = QCheckBox("Mostrar aviso ao capturar")
        self.c_notify.setChecked(get("notify"))
        self.c_auto = QCheckBox("Iniciar com o sistema")
        self.c_auto.setChecked(get("autostart"))
        for c in (self.c_save, self.c_notify, self.c_auto):
            g.addRow(c)
        tabs.addTab(t2, "Geral")

        t3 = QWidget()
        a = QVBoxLayout(t3)
        about = QLabel("<h3>Markshot</h3>Captura de região para Windows e Linux.<br>"
                       "Arraste para selecionar; ao soltar, o print vai para a área de "
                       "transferência.<br><br>Esc cancela, botão direito cancela.")
        about.setWordWrap(True)
        a.addWidget(about)
        a.addStretch()
        tabs.addTab(t3, "Sobre")

        save = QPushButton("Salvar")
        save.clicked.connect(self.apply)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(save, alignment=Qt.AlignRight)

    @staticmethod
    def shortcut_note():
        if IS_WIN:
            return ("Se o Print Screen ainda abrir a Ferramenta de Captura, desative em "
                    "Configurações › Acessibilidade › Teclado › “Usar o botão Print Screen”.")
        if IS_GNOME:
            return ("No GNOME o atalho é registrado no próprio sistema "
                    "(Configurações › Teclado › Atalhos personalizados).")
        return ("Neste ambiente o atalho global não pode ser registrado automaticamente. "
                "Crie um atalho do sistema para o comando: markshot --capture")

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta dos prints", self.folder.text())
        if d:
            self.folder.setText(d)

    def apply(self):
        s = settings()
        s.setValue("hk_capture", self.k_capture.keySequence().toString())
        s.setValue("hk_edit", self.k_edit.keySequence().toString())
        s.setValue("folder", self.folder.text())
        s.setValue("save_file", self.c_save.isChecked())
        s.setValue("notify", self.c_notify.isChecked())
        s.setValue("autostart", self.c_auto.isChecked())
        set_autostart(self.c_auto.isChecked())
        errs = self.daemon.apply_hotkeys()
        self.status.setText("Salvo." if not errs else "Atenção: " + "; ".join(errs))


# ----------------------------------------------------------------- daemon ----
class Daemon(QObject):
    def __init__(self):
        super().__init__()
        self.overlay = None
        self.settings_win = None
        self.icon = QIcon(resource("logo.png"))
        self.tray = QSystemTrayIcon(self.icon)
        self.tray.setToolTip(APP)
        menu = QMenu()
        for label, fn in (("Capturar região", lambda: self.capture(False, 200)),
                          ("Capturar com editor", lambda: self.capture(True, 200)),
                          ("Configurações…", self.show_settings),
                          ("Sair", QApplication.quit)):
            act = QAction(label, menu)
            act.triggered.connect(fn)
            menu.addAction(act)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self.capture(False, 200) if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()
        self.win_keys = WinHotkeys() if IS_WIN else None
        if self.win_keys:
            self.win_keys.pressed.connect(lambda a: self.capture(a == "edit"))
        self.apply_hotkeys()

    def apply_hotkeys(self):
        if os.environ.get("MARKSHOT_SELFTEST"):
            return []                  # teste não pode reapontar os atalhos do sistema
        mapping = {"capture": get("hk_capture"), "edit": get("hk_edit")}
        if IS_WIN:
            return self.win_keys.register(mapping)
        if IS_GNOME:
            return apply_gnome(mapping)
        return []

    def show_settings(self):
        if not self.settings_win:
            self.settings_win = SettingsWindow(self)
        self.settings_win.show()
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    def capture(self, edit=False, delay=60, auto_sel=None):
        if self.overlay:
            return
        QTimer.singleShot(delay, lambda: self._capture(edit, auto_sel))

    def _capture(self, edit, auto_sel):
        pix, screen = grab_screen()
        if not pix:
            self.tray.showMessage(APP, "Não foi possível capturar a tela.",
                                  QSystemTrayIcon.Warning)
            return
        self.overlay = Overlay(pix, screen, edit, self.on_result, auto_sel)
        self.overlay.done.connect(lambda: setattr(self, "overlay", None))

    def on_result(self, img):
        # a imagem já foi para a área de transferência em Overlay.finish()
        path = ""
        if get("save_file"):
            path = os.path.join(screenshots_dir(), time.strftime("markshot-%Y%m%d-%H%M%S.png"))
            img.save(path, "PNG")
        if get("notify"):
            self.tray.showMessage(APP, "Print copiado" + (f" e salvo em {path}" if path else ""),
                                  self.icon, 3000)
        if os.environ.get("MARKSHOT_SELFTEST"):
            print("selftest:", img.width(), "x", img.height(), path)
            QTimer.singleShot(500, QApplication.quit)

    # mensagens de outras instâncias (--capture etc.)
    def handle(self, cmd):
        cmd = cmd.strip()
        if cmd.startswith("capture"):
            self.capture("edit" in cmd)
        elif cmd == "settings":
            self.show_settings()
        elif cmd == "quit":
            QApplication.quit()


def send_to_running(cmd):
    sock = QLocalSocket()
    sock.connectToServer("markshot-" + os.environ.get("USER", os.environ.get("USERNAME", "u")))
    if sock.waitForConnected(500):
        sock.write((cmd + "\n").encode())
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return True
    return False


def main():
    args = sys.argv[1:]
    cmd = ("capture edit" if "--edit" in args else "capture") if "--capture" in args \
        else "settings" if "--settings" in args else "quit" if "--quit" in args else ""
    if cmd and send_to_running(cmd):
        return 0
    if cmd == "quit":
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("markshot")
    app.setWindowIcon(QIcon(resource("logo.png")))
    app.setQuitOnLastWindowClosed(False)

    name = "markshot-" + os.environ.get("USER", os.environ.get("USERNAME", "u"))
    if send_to_running("noop"):
        return 0                       # já está rodando
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)
    if "--selftest" in args:
        os.environ["MARKSHOT_SELFTEST"] = "1"
    daemon = Daemon()

    def on_conn():
        c = server.nextPendingConnection()
        c.readyRead.connect(lambda: daemon.handle(bytes(c.readAll()).decode()))
    server.newConnection.connect(on_conn)

    if "--selftest" in args:
        os.environ["MARKSHOT_SELFTEST"] = "1"
        QTimer.singleShot(500, lambda: daemon.capture(False, 0, (100, 100, 400, 250)))
    elif cmd.startswith("capture"):
        daemon.capture("edit" in cmd)
    elif cmd == "settings" or "--settings" in args:
        daemon.show_settings()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
