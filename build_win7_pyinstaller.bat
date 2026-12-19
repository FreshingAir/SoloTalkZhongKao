@echo off
setlocal
cd /d "%~dp0"

rem ===================================================
rem  SoloTalk Zhongkao build: PyInstaller (onedir) for Windows 7
rem  - Must run with Python 3.8 x64 (Win7 cannot run Python 3.9+).
rem  - Uses fixed-dependency requirements-win7.txt.
rem  - PyInstaller 6.x (supports Win7 as long as Python is 3.8).
rem  NOTE: keep this file PURE ASCII and CRLF. Chinese text here crashes
rem        cmd on GBK systems.
rem ===================================================

rem ---- check Vosk model (single-line ifs only) ----
if exist "vosk-model-small-en-us-0.15\am\final.mdl" goto :have_model
echo [WARN] vosk-model-small-en-us-0.15 not found.
echo [WARN] Building WITHOUT voice auto-grading.
goto :after_model
:have_model
echo [OK] Vosk English model found, will be bundled.
set HAVE_MODEL=1
:after_model

echo.
echo ================================================
echo  [1/3] Installing Win7-compatible deps (Python 3.8)
echo ================================================
python -m pip install --upgrade pip
for /f "usebackq tokens=* eol=#" %%L in (`type requirements-win7.txt`) do (
  echo ^>^>^> pip install %%L
  python -m pip install %%L
  if errorlevel 1 (
    echo %%L | findstr /b /i "fastembed tokenizers onnxruntime" >nul && (
      echo [WARN] optional package failed, continue: %%L
    ) || (
      echo [ERROR] pip install failed: %%L
      goto :fail
    )
  )
)
python -m pip install "pyinstaller>=6.11,<7"
if errorlevel 1 goto :fail
rem ---- verify PyQt5 etc. really importable before touching them ----
python -c "import sys, importlib.util as u; print(sys.version); import PyQt5, PyQt5.QtCore, pyttsx3, sounddevice, vosk, numpy, scipy, onnxruntime; print('fastembed:', bool(u.find_spec('fastembed')), 'mpv:', bool(u.find_spec('mpv')))"
if errorlevel 1 (
  echo [ERROR] Python deps self-check failed - PyQt5 or another package is missing.
  goto :fail
)

rem PyQt5-Qt5 ships an old MSVCP140.dll. Loading it before onnxruntime crashes
rem with 0xC0000005. Replace it with the newer system VC++ runtime so Qt and
rem onnxruntime share one runtime. (Win7 target: keep only what exists.)
for /f "delims=" %%P in ('python -c "import PyQt5,os;print(os.path.dirname(PyQt5.__file__))"') do set "PYQT_DIR=%%P"
if not defined PYQT_DIR goto :msvc_done
for %%D in (msvcp140.dll msvcp140_1.dll msvcp140_2.dll vcruntime140.dll vcruntime140_1.dll concrt140.dll) do if exist "%SystemRoot%\System32\%%D" if exist "%PYQT_DIR%\Qt5\bin\%%D" copy /y "%SystemRoot%\System32\%%D" "%PYQT_DIR%\Qt5\bin\%%D" >nul
:msvc_done

rem ---- ensure clean entry file main.py ----
if exist "main.py" goto :have_main
for %%F in (SoloTalk*.py) do copy /y "%%F" "main.py" >nul
:have_main
if exist "main.py" goto :run_pyi
echo [ERROR] cannot find main.py.
goto :fail

:run_pyi
echo.
echo ================================================
echo  [2/3] PyInstaller onedir build (Win7)
echo ================================================
rem sounddevice is a single-file module; --collect-all misses its PortAudio DLL.
for /f "delims=" %%D in ('python -c "import glob,os,sounddevice as s; p=os.path.join(os.path.dirname(s.__file__),'_sounddevice_data','portaudio-binaries'); import sys; print(glob.glob(os.path.join(p,'libportaudio*.dll'))[0])"') do set "PA_DLL=%%D"
if not defined PA_DLL (
  echo [ERROR] PortAudio DLL not found in sounddevice package.
  goto :fail
)
echo [OK] PortAudio: %PA_DLL%

set "PA_ADD=;sounddevice\_sounddevice_data\portaudio-binaries"
set "PYI_DATA="
if defined HAVE_MODEL set "PYI_DATA=--add-data %CD%\vosk-model-small-en-us-0.15;vosk-model-small-en-us-0.15"
set HAVE_BGE=
if exist "bge-small-en-v1.5\model_optimized.onnx" set HAVE_BGE=1
if exist "bge-small-en-v1.5\onnx\model.onnx" set HAVE_BGE=1
if defined HAVE_BGE set "PYI_DATA=%PYI_DATA% --add-data %CD%\bge-small-en-v1.5;bge-small-en-v1.5"
if exist "material" set "PYI_DATA=%PYI_DATA% --add-data %CD%\material;material"

pyinstaller --noconfirm --onedir --windowed ^
  --name SoloTalkZhongKao-Win7 ^
  --icon "%CD%\icon.ico" ^
  --distpath build_pyi_win7 --workpath build_pyi_win7_work --specpath build_pyi_win7_spec ^
  %PYI_DATA% ^
  --add-binary "%PA_DLL%%PA_ADD%" ^
  --collect-all pyttsx3 ^
  --collect-all mpv ^
  --collect-all vosk ^
  --collect-all fastembed ^
  --hidden-import onnxruntime ^
  --exclude-module onnxruntime.quantization ^
  --exclude-module onnxruntime.transformers ^
  --exclude-module onnxruntime.tools ^
  --exclude-module onnxruntime.datasets ^
  main.py
if errorlevel 1 goto :fail

set "DIST=build_pyi_win7\SoloTalkZhongKao-Win7"
if not exist "%DIST%" (
  echo [ERROR] PyInstaller did not produce %DIST%
  goto :fail
)

rem ---- locate Inno Setup (6 or 7) ----
set "ISCC="
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 7\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 7\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe"
if defined ISCC goto :have_iscc
echo [WARN] Inno Setup not found, skipping installer.
echo [WARN] Ship this folder instead: %DIST%
goto :done

:have_iscc
echo.
echo ================================================
echo  [3/3] Building installer with Inno: %ISCC%
echo  Source folder: %DIST%
echo ================================================
"%ISCC%" "/DSrcDir=%DIST%" "/DOutBase=%CD%\installer\SoloTalk-Win7-Setup" installer.iss
if errorlevel 1 echo [WARN] Inno compile failed (installer.iss). App folder is ready.

:done
echo.
echo DONE! App folder: %DIST%
echo Installer: installer\SoloTalk-Win7-Setup.exe
pause
exit /b 0

:fail
echo.
echo [ERROR] build failed. See messages above.
pause
exit /b 1
