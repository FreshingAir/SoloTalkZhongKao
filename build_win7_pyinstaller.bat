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
python -m pip install "pyinstaller>=6.14.0,<6.15"
if errorlevel 1 goto :fail
rem ---- verify PyQt5 etc. really importable before touching them ----
python -c "import sys, importlib.util as u; print(sys.version); import PyQt5, PyQt5.QtCore, pyttsx3, sounddevice, vosk, numpy, scipy, onnxruntime; print('fastembed:', bool(u.find_spec('fastembed')), 'mpv:', bool(u.find_spec('mpv')))"
if errorlevel 1 (
  echo [ERROR] Python deps self-check failed - PyQt5 or another package is missing.
  goto :fail
)

rem IMPORTANT (Win7): do NOT overwrite PyQt5 bundled VC runtime (14.26) with the
rem system/runner one (14.4x/14.5x). Newer msvcp140.dll imports
rem GetSystemTimePreciseAsFileTime / CopyFile2 / CreateFile2 (Win8+ only) and fails
rem to load on Win7 with "procedure could not be found" -> QtWidgets import fails.
rem We keep 14.26 (verified: no Win8+ API imports) and copy it to exe dir/_internal too.
for /f "delims=" %%P in ('python -c "import PyQt5,os;print(os.path.dirname(PyQt5.__file__))"') do set "PYQT_DIR=%%P"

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
rem optional deps: only collect when installed (Win7 build has no fastembed; semantic uses ORT+tokenizers)
set "PYI_OPT="
python -c "import importlib.util as u, sys; sys.exit(0 if u.find_spec('fastembed') else 1)" && set "PYI_OPT=%PYI_OPT% --collect-all fastembed"
python -c "import importlib.util as u, sys; sys.exit(0 if u.find_spec('onnxruntime') else 1)" && set "PYI_OPT=%PYI_OPT% --hidden-import onnxruntime"
python -c "import importlib.util as u, sys; sys.exit(0 if u.find_spec('tokenizers') else 1)" && set "PYI_OPT=%PYI_OPT% --collect-all tokenizers"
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
  %PYI_DATA% %PYI_OPT% ^
  --add-binary "%PA_DLL%%PA_ADD%" ^
  --collect-all pyttsx3 ^
  --collect-all mpv ^
  --collect-all vosk ^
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

rem ---- copy full Qt runtime into _internal (Win7: platforms/qwindows.dll etc.) ----
if not defined PYQT_DIR goto :qt_done
if not exist "%PYQT_DIR%\Qt5" goto :qt_done
xcopy "%PYQT_DIR%\Qt5\bin" "%DIST%\_internal\PyQt5\Qt5\bin" /e /i /y /q >nul
xcopy "%PYQT_DIR%\Qt5\plugins" "%DIST%\_internal\PyQt5\Qt5\plugins" /e /i /y /q >nul
if not exist "%DIST%\_internal\PyQt5\Qt5\plugins\platforms\qwindows.dll" (
  echo [ERROR] qwindows.dll missing in _internal after Qt copy
  goto :fail
)
echo [OK] Qt runtime copied into _internal
:qt_done

rem ---- VC runtime 14.26 (Win7-compatible) -> exe dir, _internal, Qt5\bin ----
if not defined PYQT_DIR goto :vc_done
for %%D in (msvcp140.dll msvcp140_1.dll msvcp140_2.dll vcruntime140.dll vcruntime140_1.dll) do if exist "%PYQT_DIR%\Qt5\bin\%%D" (copy /y "%PYQT_DIR%\Qt5\bin\%%D" "%DIST%\%%D" >nul & copy /y "%PYQT_DIR%\Qt5\bin\%%D" "%DIST%\_internal\%%D" >nul & if exist "%DIST%\_internal\PyQt5\Qt5\bin" copy /y "%PYQT_DIR%\Qt5\bin\%%D" "%DIST%\_internal\PyQt5\Qt5\bin\%%D" >nul)
if exist "%SystemRoot%\System32\concrt140.dll" (copy /y "%SystemRoot%\System32\concrt140.dll" "%DIST%\concrt140.dll" >nul & copy /y "%SystemRoot%\System32\concrt140.dll" "%DIST%\_internal\concrt140.dll" >nul)
:vc_done
rem ---- Win7 UCRT forwarders + ucrtbase -> exe dir and _internal ----
for %%D in (ucrtbase.dll api-ms-win-crt-heap-l1-1-0.dll api-ms-win-crt-runtime-l1-1-0.dll api-ms-win-crt-string-l1-1-0.dll api-ms-win-crt-math-l1-1-0.dll api-ms-win-crt-stdio-l1-1-0.dll api-ms-win-crt-convert-l1-1-0.dll api-ms-win-crt-time-l1-1-0.dll api-ms-win-crt-locale-l1-1-0.dll api-ms-win-crt-filesystem-l1-1-0.dll api-ms-win-crt-environment-l1-1-0.dll api-ms-win-crt-utility-l1-1-0.dll api-ms-win-crt-process-l1-1-0.dll api-ms-win-crt-multibyte-l1-1-0.dll api-ms-win-crt-conio-l1-1-0.dll api-ms-win-crt-private-l1-1-0.dll) do if exist "%SystemRoot%\System32\%%D" (copy /y "%SystemRoot%\System32\%%D" "%DIST%\%%D" >nul & copy /y "%SystemRoot%\System32\%%D" "%DIST%\_internal\%%D" >nul)
echo [OK] Win7 runtime DLLs copied

rem ---- Win7-compatible libmpv -> mpv_dll (2023-09-17; newer builds import Win8+ APIs) ----
set "MPV_NAME=mpv-dev-x86_64-20230917-git-181eddc.7z"
set "MPV_TMP=%TEMP%\solotalk_mpv_pkg"
if not exist "%MPV_TMP%" mkdir "%MPV_TMP%"
if not exist "%MPV_TMP%\%MPV_NAME%" curl.exe -L -sS -A "SoloTalk Desktop (Windows)" -o "%MPV_TMP%\%MPV_NAME%" "https://downloads.sourceforge.net/project/mpv-player-windows/libmpv/%MPV_NAME%"
if not exist "%MPV_TMP%\7zr.exe" curl.exe -L -sS -o "%MPV_TMP%\7zr.exe" "https://www.7-zip.org/a/7zr.exe"
"%MPV_TMP%\7zr.exe" x -y "-o%MPV_TMP%" "%MPV_TMP%\%MPV_NAME%" libmpv-2.dll >nul
if not exist "%DIST%\mpv_dll" mkdir "%DIST%\mpv_dll"
copy /y "%MPV_TMP%\libmpv-2.dll" "%DIST%\mpv_dll\libmpv-2.dll" >nul
echo %MPV_NAME%>"%DIST%\mpv_dll\_mpv_src.txt"
echo [OK] Win7 libmpv installed into mpv_dll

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
