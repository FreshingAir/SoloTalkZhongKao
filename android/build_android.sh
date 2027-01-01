#!/usr/bin/env bash
# SoloTalk Android（电脑版原版 UI + PySide6/Qt for Android）一键构建脚本
# 运行环境：WSL Ubuntu（或任意 Linux），依赖见 android/README.md
#
# 用法:
#   wsl -d Ubuntu -- bash /mnt/e/SoloTalk/android/build_android.sh
# 可选环境变量:
#   SOLOTALK_BUILD_DIR  构建工作目录（默认 ~/apps/solotalk，可复用 .buildozer 缓存）
#   SOLOTALK_OUT_DIR    APK 输出目录（默认 <repo>/android/dist）
#   SOLOTALK_WHEEL_DIR  PySide6/shiboken6 Android wheel 缓存目录（默认 ~/android-wheels）
#   SOLOTALK_DEPS_DIR   onnxruntime/vosk AAR 缓存目录（默认 ~/solotalk_deps）
#   SOLOTALK_VENV       含 buildozer 的 Python 虚拟环境（默认 ~/qt-venv）
#   ANDROID_HOME / ANDROID_NDK_HOME / JAVA_HOME  可覆盖 SDK/NDK/JDK 路径
set -euo pipefail

ANDROID_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$ANDROID_DIR/.." && pwd)"
APP_SRC="$ANDROID_DIR/app"

BUILD_DIR="${SOLOTALK_BUILD_DIR:-$HOME/apps/solotalk}"
WHEEL_DIR="${SOLOTALK_WHEEL_DIR:-$HOME/android-wheels}"
DEPS_DIR="${SOLOTALK_DEPS_DIR:-$HOME/solotalk_deps}"
ANDROID_SDK="${ANDROID_HOME:-${ANDROIDSDK:-$HOME/android-sdk}}"
ANDROID_NDK="${ANDROID_NDK_HOME:-${ANDROIDNDK:-$HOME/android-ndk-r28c}}"
VENV="${SOLOTALK_VENV:-$HOME/qt-venv}"
ORT_INCLUDE="${SOLOTALK_ORT_INCLUDE:-$HOME/ort_include/onnxruntime/core/session}"
OUT_DIR="${SOLOTALK_OUT_DIR:-$REPO_ROOT/android/dist}"
export JAVA_HOME="${JAVA_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}"

export ANDROIDSDK="$ANDROID_SDK" ANDROID_HOME="$ANDROID_SDK"
export ANDROIDNDK="$ANDROID_NDK" ANDROID_NDK_HOME="$ANDROID_NDK"
export SOLOTALK_BUILD_DIR="$BUILD_DIR" SOLOTALK_WHEEL_DIR="$WHEEL_DIR"
export SOLOTALK_ANDROID_LIBS="$BUILD_DIR/android_libs/arm64-v8a"
export SOLOTALK_LIBCXX="$BUILD_DIR/android_libs/arm64-v8a/libc++_shared.so"
export PYTHONFORANDROID_PREREQUISITES_INSTALL_INTERACTIVE=0
# 让 buildozer 及其子进程（cython、p4a 等）使用虚拟环境里的工具
export VIRTUAL_ENV="$VENV"
export PATH="$VENV/bin:$PATH"

log()  { printf '\n\033[1;36m[build_android]\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31m[build_android] 错误:\033[0m %s\n' "$*" >&2; exit 1; }

[ -x "$VENV/bin/python" ] || die "找不到虚拟环境 $VENV（可用 SOLOTALK_VENV 指定含 buildozer 的 venv）"
[ -f "$ANDROID_SDK/platforms/android-35/android.jar" ] || die "缺少 Android SDK 平台 android-35: $ANDROID_SDK"
CLANG="$ANDROID_NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android28-clang"
[ -x "$CLANG" ] || die "缺少 NDK r28c 编译器: $CLANG"
for t in rsync unzip zip javac jar readelf python3; do
  command -v "$t" >/dev/null 2>&1 || die "缺少命令: $t"
done

fetch() { # $1=url $2=dest
  local url="$1" dest="$2"
  [ -s "$dest" ] && return 0
  mkdir -p "$(dirname "$dest")"
  log "下载 $(basename "$dest") ..."
  curl -fL --retry 3 --connect-timeout 20 -o "$dest.part" "$url" || die "下载失败: $url"
  mv "$dest.part" "$dest"
}

PYSIDE_WHL="$WHEEL_DIR/pyside6-6.12.1-6.12.1-cp310-abi3-android_aarch64.whl"
SHIBOKEN_WHL="$WHEEL_DIR/shiboken6-6.12.1-6.12.1-cp310-abi3-android_aarch64.whl"
ORT_AAR="$DEPS_DIR/onnxruntime-android-1.32.0.aar"
VOSK_AAR="$DEPS_DIR/vosk-android-0.3.75.aar"
fetch "https://download.qt.io/official_releases/QtForPython/pyside6/pyside6-6.12.1-6.12.1-cp310-abi3-android_aarch64.whl" "$PYSIDE_WHL"
fetch "https://download.qt.io/official_releases/QtForPython/shiboken6/shiboken6-6.12.1-6.12.1-cp310-abi3-android_aarch64.whl" "$SHIBOKEN_WHL"
fetch "https://repo1.maven.org/maven2/com/microsoft/onnxruntime/onnxruntime-android/1.32.0/onnxruntime-android-1.32.0.aar" "$ORT_AAR"
fetch "https://repo1.maven.org/maven2/com/alphacephei/vosk-android/0.3.75/vosk-android-0.3.75.aar" "$VOSK_AAR"

# 1) 同步 Android 版源码到构建目录（保留 .buildozer / android_libs 等缓存）
log "同步源码 $APP_SRC -> $BUILD_DIR"
mkdir -p "$BUILD_DIR"/{android_libs/arm64-v8a,jars,resources/packages}
rsync -a --exclude '__pycache__' --exclude '*.pyc' "$APP_SRC"/ "$BUILD_DIR"/

# 2) 原生库与 Java 桥接
log "准备原生库与 Java 桥接"
unzip -o -q -j "$PYSIDE_WHL" \
  'PySide6/QtMultimedia.abi3.so' 'PySide6/QtSvg.abi3.so' 'PySide6/QtTextToSpeech.abi3.so' \
  'PySide6/Qt/plugins/multimedia/libplugins_multimedia_androidmediaplugin_arm64-v8a.so' \
  -d "$BUILD_DIR/android_libs/arm64-v8a"
unzip -o -q -j "$PYSIDE_WHL" \
  'PySide6/jar/Qt6Android.jar' 'PySide6/jar/Qt6AndroidBindings.jar' 'PySide6/jar/Qt6AndroidMultimedia.jar' \
  -d "$BUILD_DIR/jars"
unzip -o -q -j "$ORT_AAR" 'jni/arm64-v8a/libonnxruntime.so' 'jni/arm64-v8a/libonnxruntime4j_jni.so' \
  -d "$BUILD_DIR/android_libs/arm64-v8a"
unzip -o -q -j "$ORT_AAR" 'classes.jar' -d "$BUILD_DIR/jars"
mv -f "$BUILD_DIR/jars/classes.jar" "$BUILD_DIR/jars/ort_classes.jar"
unzip -o -q -j "$VOSK_AAR" 'jni/arm64-v8a/libvosk.so' -d "$BUILD_DIR/android_libs/arm64-v8a"
# PySide6 6.12.1 的 abi3 绑定依赖 NDK r30 的 libc++_shared（含 __hash_memory），已随仓库预置
cp -f "$APP_SRC/prebuilt/arm64-v8a/libc++_shared.so" "$BUILD_DIR/android_libs/arm64-v8a/libc++_shared.so"

TMP_CLS="$(mktemp -d)"
trap 'rm -rf "$TMP_CLS"' EXIT
javac -source 8 -target 8 -encoding UTF-8 -Xlint:-options \
  -classpath "$BUILD_DIR/jars/ort_classes.jar:$ANDROID_SDK/platforms/android-35/android.jar" \
  -d "$TMP_CLS" "$BUILD_DIR/java/org/solotalk/SoloBridge.java" || die "SoloBridge.java 编译失败"
jar cf "$BUILD_DIR/jars/solotalk_bridge.jar" -C "$TMP_CLS" .

if [ -f "$ORT_INCLUDE/onnxruntime_c_api.h" ]; then
  log "编译 libsolotalk_ort.so"
  "$CLANG" -shared -fPIC -I"$ORT_INCLUDE" \
    -o "$BUILD_DIR/android_libs/arm64-v8a/libsolotalk_ort.so" \
    "$BUILD_DIR/native/ortshim.c" "$BUILD_DIR/android_libs/arm64-v8a/libonnxruntime.so" -llog -ldl \
    || die "ortshim.c 编译失败"
else
  log "未找到 ORT 头文件 $ORT_INCLUDE，使用仓库预编译 libsolotalk_ort.so"
  cp -f "$APP_SRC/prebuilt/arm64-v8a/libsolotalk_ort.so" "$BUILD_DIR/android_libs/arm64-v8a/libsolotalk_ort.so"
fi

# 3) 模型 zip 从原桌面工程的模型目录按需打包（模型本体不入库）
RES_DIR="$BUILD_DIR/resources"
if [ ! -s "$RES_DIR/vosk-model.zip" ]; then
  [ -d "$REPO_ROOT/vosk-model-small-en-us-0.15" ] || die "缺少 vosk 模型目录: $REPO_ROOT/vosk-model-small-en-us-0.15"
  log "打包 resources/vosk-model.zip"
  rm -f "$RES_DIR/vosk-model.zip"
  (cd "$REPO_ROOT/vosk-model-small-en-us-0.15" && zip -q -r "$RES_DIR/vosk-model.zip" .)
fi
if [ ! -s "$RES_DIR/bge.zip" ]; then
  [ -d "$REPO_ROOT/bge-small-en-v1.5" ] || die "缺少 bge 模型目录: $REPO_ROOT/bge-small-en-v1.5"
  log "打包 resources/bge.zip"
  rm -f "$RES_DIR/bge.zip"
  (cd "$REPO_ROOT/bge-small-en-v1.5" && zip -q -r "$RES_DIR/bge.zip" .)
fi

# 4) 生成 buildozer.spec（配方 / jar / 输出目录都要绝对路径）
log "生成 $BUILD_DIR/buildozer.spec"
sed -e "s|@BUILD_DIR@|$BUILD_DIR|g" \
    -e "s|@ANDROID_SDK@|$ANDROID_SDK|g" \
    -e "s|@ANDROID_NDK@|$ANDROID_NDK|g" \
    "$ANDROID_DIR/buildozer.spec.in" > "$BUILD_DIR/buildozer.spec"

# 5) 按 NEEDED 依赖闭包裁剪 Qt 库；返回 0=无需裁剪或已裁完，1=本次裁剪了文件（需要重新打包）
trim_libs() {
  python3 "$ANDROID_DIR/tools/analyze_qt.py"
  local list="$BUILD_DIR/.qt_trim_remove.txt" cnt=0
  [ -f "$list" ] && cnt=$(sed '/^[[:space:]]*$/d' "$list" | wc -l)
  if [ "$cnt" -gt 0 ]; then
    python3 "$ANDROID_DIR/tools/trim_qt_libs.py"
    return 1
  fi
  return 0
}

buildozer_once() {
  rm -f "$BUILD_DIR"/solotalk-*-debug.apk
  local logf="$BUILD_DIR/buildozer.log"
  log "运行 buildozer android debug（日志: $logf）"
  set +e
  ( cd "$BUILD_DIR" && "$VENV/bin/python" -m buildozer android debug > "$logf" 2>&1 )
  local rc=$?
  set -e
  if [ "$rc" -ne 0 ]; then
    tail -n 40 "$logf" >&2 || true
    die "buildozer 失败（退出码 $rc），完整日志见 $logf"
  fi
}

log "第一步：裁剪 Qt 库"
trim_libs || true

buildozer_once

log "第二步：复查是否有配方重新拷入的多余 Qt 库"
if ! trim_libs; then
  log "检测到新拷入的 Qt 库，已裁剪；重新打包 APK 使其生效"
  buildozer_once
fi

APK="$(ls -t "$BUILD_DIR"/solotalk-*-debug.apk 2>/dev/null | head -n 1 || true)"
[ -n "$APK" ] || die "未找到生成的 APK"
mkdir -p "$OUT_DIR"
OUT_APK="$OUT_DIR/SoloTalk-desktopui-arm64-v8a-slim-debug.apk"
cp -f "$APK" "$OUT_APK"

log "构建完成"
echo "APK : $OUT_APK"
echo "大小: $(du -h "$OUT_APK" | cut -f1) ($(stat -c %s "$OUT_APK") 字节)"
echo "安装: adb install -r \"$OUT_APK\""
