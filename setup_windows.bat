@echo off
setlocal

python -m pip install opencv-python numpy pandas python-dateutil tzdata six setuptools==80.9.0 click pillow face-recognition-models dlib-bin==20.0.0
if errorlevel 1 exit /b 1

python -m pip install face-recognition --no-deps
if errorlevel 1 exit /b 1

echo Windows setup complete.
