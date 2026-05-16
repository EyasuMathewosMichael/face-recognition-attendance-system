# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

block_cipher = None

# Paths to data-heavy packages that need to be bundled
face_recognition_models_path = r"C:\Users\WINDOWS1\AppData\Roaming\Python\Python314\site-packages\face_recognition_models"
dlib_path = r"C:\Users\WINDOWS1\AppData\Roaming\Python\Python314\site-packages\dlib"

a = Analysis(
    ['app.py'],
    pathex=['.'],
    binaries=[],
    datas=[
        # Bundle face recognition model files
        (os.path.join(face_recognition_models_path, 'models'), 'face_recognition_models/models'),
        # Bundle dlib data files if any
        (dlib_path, 'dlib'),
        # Bundle OpenCV Haar cascade XML files
        (r"C:\Users\WINDOWS1\AppData\Roaming\Python\Python314\site-packages\cv2\data", 'cv2/data'),
    ],
    hiddenimports=[
        'face_recognition',
        'face_recognition_models',
        'dlib',
        'cv2',
        'numpy',
        'PIL',
        'PIL.Image',
        'PIL.ImageTk',
        'pandas',
        'sqlite3',
        'tkinter',
        'tkinter.ttk',
        'tkinter.filedialog',
        'tkinter.messagebox',
        'tkinter.simpledialog',
        'smtplib',
        'email',
        'email.mime',
        'email.mime.text',
        'email.mime.multipart',
        'email.mime.base',
        'csv',
        'pathlib',
        'datetime',
        'pkg_resources',
        'pkg_resources.py2_compat',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='AttendanceSystem',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # No console window (GUI app)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,              # Add an .ico file path here if you have one
)
