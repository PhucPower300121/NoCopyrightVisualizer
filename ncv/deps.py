"""NCV - NoCopyrightVisualizer: port của NCS_Spectrum_GLava (Roonil) sang Python (Windows / Linux).

pip install PyOpenGL glfw pygame-ce numpy imageio-ffmpeg
tkinter: có sẵn trong Python cho Windows; Linux cần cài thêm (Debian/Ubuntu: sudo apt install python3-tk).
Chạy: python ncs_visualizer.py [file nhạc hoặc video...]
Phím (cửa sổ visualizer): Space phát/dừng | <- -> tua 5s | N/P bài sau/trước | L lặp | O mở nhạc | Esc
Cần OpenGL >= 4.3 (image atomics): Windows và Linux (driver Mesa/NVIDIA/AMD). macOS chỉ có OpenGL 4.1 nên chưa chạy được.
"""
from .i18n import T
import os
import sys
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import io
import base64
import time
import struct
import shutil
import tempfile
import subprocess
import queue
import collections
import wave
import threading
def _missing_dependency(e):
    """Explain a missing library in plain words (with the Linux package names) instead of a bare ImportError traceback."""
    name = (getattr(e, "name", "") or str(e)).split(".")[0]
    if "tkinter" in name or "tkinter" in str(e):
        msg = (T("Thiếu tkinter (thư viện giao diện).\n  Windows: cài lại Python và tick 'tcl/tk and IDLE'.\n"
               "  Debian/Ubuntu: sudo apt install python3-tk\n  Fedora: sudo dnf install python3-tkinter\n  Arch: sudo pacman -S tk"))
    else:
        pip = {"numpy": "numpy", "glfw": "glfw", "pygame": "pygame-ce", "OpenGL": "PyOpenGL"}.get(name, name)
        msg = (T("Thiếu thư viện '%s'. Cài bằng: pip install %s\n  (Linux báo 'externally-managed-environment': dùng môi trường ảo: "
               "python3 -m venv .venv && .venv/bin/pip install PyOpenGL glfw pygame-ce numpy imageio-ffmpeg)") % (name, pip))
    sys.stderr.write(T("NCV không khởi động được: ") + msg + "\n")
    raise SystemExit(1)


try:
    import numpy as np
    import glfw
    import pygame
    import pygame.sndarray
    import OpenGL
    OpenGL.USE_ACCELERATE = False  # tránh PyOpenGL_accelerate (Cython) gây lỗi GIL với Python 3.14
    from OpenGL.GL import shaders as glsh
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    from .i18n import install_tk_shim
    install_tk_shim(ttk)
except ImportError as _e:
    _missing_dependency(_e)
import colorsys
import re
import json
import hashlib
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
