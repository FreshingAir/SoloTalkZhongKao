@echo off
setlocal
cd /d "%~dp0"

rem ===================================================
rem  SoloTalk Zhongkao build: PyInstaller (onedir, fast) + Inno
rem  Mirrors the PyInstaller job in .github/workflows/build.yml
rem  NOTE: keep this file PURE ASCII and CRLF. Chinese
rem        text here crashes cmd on GBK systems.
rem ===================================================

rem ---- check Vosk model (single-line ifs only) ----
if exist "vosk-model-small-en-us-0.15\am\final.mdl" goto :have_model
echo [WARN] vosk-model-small-en-us-0.15 not found.
echo [WARN] Building WITHOUT voice auto-grading. Put the model folder here to enable it.
goto :after_model
:have_model
echo [OK] Vosk English model found, will be bundled.
set HAVE_MODEL=1
:after_model

echo.
echo ================================================
echo  [1/4] Installing build & runtime dependencies
echo ================================================
python -m pip install --upgrade pip
python -m pip install PyQt5 pyttsx3 sounddevice vosk python-mpv numpy scipy edge-tts fastembed onnxruntime pyinstaller
if errorlevel 1 goto :fail

rem ---- PyQt5-Qt5 ships an old MSVCP140.dll (14.26). Loading it before
rem      onnxruntime crashes with 0xC0000005. Replace it with the newer
rem      system VC++ runtime so Qt and onnxruntime share one runtime. ----
for /f "delims=" %%P in ('python -c "import PyQt5,os;print(os.path.dirname(PyQt5.__file__))"') do set "PYQT_DIR=%%P"
if not defined PYQT_DIR goto :msvc_done
for %%D in (msvcp140.dll msvcp140_1.dll msvcp140_2.dll vcruntime140.dll vcruntime140_1.dll concrt140.dll) do if exist "%SystemRoot%\System32\%%D" if exist "%PYQT_DIR%\Qt5\bin\%%D" copy /y "%SystemRoot%\System32\%%D" "%PYQT_DIR%\Qt5\bin\%%D" >nul
:msvc_done

rem ---- ensure clean entry file main.py ----
if exist "main.py" goto :have_main
for %%F in (SoloTalk*.py) do copy /y "%%F" "main.py" >nul
:have_main
if exist "main.py" goto :run_pyi
echo [ERROR] cannot find the main python file (expect a SoloTalk*.py here).
goto :fail

:run_pyi
echo.
echo ================================================
echo  [2/4] PyInstaller onedir build (no C compile)
echo ================================================
rem sounddevice is a single-file module; --collect-all misses its PortAudio DLL.
rem Locate the DLL inside the wheel and place it on the runtime search path.
for /f "delims=" %%D in ('python -c "import glob,os,sounddevice as s; p=os.path.join(os.path.dirname(s.__file__),'_sounddevice_data','portaudio-binaries'); import sys; print(glob.glob(os.path.join(p,'libportaudio*.dll'))[0])"') do set "PA_DLL=%%D"
if not defined PA_DLL (
  echo [ERROR] PortAudio DLL not found in sounddevice package.
  goto :fail
)
echo [OK] PortAudio: %PA_DLL%

rem use absolute source path: with --specpath, relative paths resolve against the .spec dir
set "PA_ADD=;sounddevice\_sounddevice_data\portaudio-binaries"
set "PYI_DATA="
if defined HAVE_MODEL set "PYI_DATA=--add-data %CD%\vosk-model-small-en-us-0.15;vosk-model-small-en-us-0.15"
rem ---- optional BGE model for semantic grading (feature degrades if absent) ----
set HAVE_BGE=
if exist "bge-small-en-v1.5\model_optimized.onnx" set HAVE_BGE=1
if exist "bge-small-en-v1.5\onnx\model.onnx" set HAVE_BGE=1
if defined HAVE_BGE set "PYI_DATA=%PYI_DATA% --add-data %CD%\bge-small-en-v1.5;bge-small-en-v1.5"
if exist "material" set "PYI_DATA=%PYI_DATA% --add-data %CD%\material;material"
rem onnxruntime DLLs are collected by PyInstaller's own hook. Do NOT use
rem --collect-all onnxruntime: its quantization/transformers/tools/datasets
rem submodules crash PyInstaller's isolated import subprocess (0xC0000005).
pyinstaller --noconfirm --onedir --windowed ^
  --name SoloTalkZhongKao ^
  --icon "%CD%\icon.ico" ^
  --distpath build_pyi --workpath build_pyi_work --specpath build_pyi_spec ^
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

set "DIST=build_pyi\SoloTalkZhongKao"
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
echo  [3/4] Building installer with Inno: %ISCC%
echo  Source folder: %DIST%
echo ================================================
"%ISCC%" "/DSrcDir=%DIST%" installer.iss
if errorlevel 1 echo [WARN] Inno compile failed (installer.iss). App folder is ready.

:done
echo.
echo DONE! App folder: %DIST%
if exist "installer\*.exe" echo Installer: installer\
pause
exit /b 0

:fail
echo.
echo [ERROR] build failed. See messages above.
pause
exit /b 1