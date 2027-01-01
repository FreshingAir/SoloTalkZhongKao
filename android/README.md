# SoloTalk Android 版（电脑版原版 UI + PySide6 / Qt for Android）

本分支把 Windows 桌面版 SoloTalk 的**原版 PyQt5 UI 代码、主题、页面与交互**整体移植到 Android 真机，不另写手机 UI：

- 桌面界面源码（`solotalk/`）原样复用，`PyQt5/` 是重导出 PySide6 的兼容层
- 仅把 Windows 专有模块替换为 Android 实现：`mpv_process`（QtMultimedia）、`recording`/`mic_test`（QAudioSource）、`tts`（离线缓存 + 纯文本静默）、`models_mgr`/`updater`/`file_assoc`/`win_key_blocker` 桩、`file_pick` 文件选择、`asr`（ctypes `libvosk.so`）、`semantic`（ctypes `libsolotalk_ort.so` + `libonnxruntime.so`）
- 手机竖屏响应式适配由 `theme.IS_ANDROID` 开关控制，桌面端行为不变
- 模型本体不随 APK 分发：首次启动从 `resources/vosk-model.zip`、`resources/bge.zip` 解压到应用数据目录，离线使用

## 一键构建

在 Windows 上用 WSL Ubuntu 运行（脚本也可直接在 Linux 下运行）：

```powershell
wsl -d Ubuntu -- bash /mnt/e/SoloTalk/android/build_android.sh
```

脚本会依次完成：同步 `android/app` 到构建目录 → 下载/解压 PySide6 与 shiboken6 wheel、onnxruntime/vosk AAR → 编译 `SoloBridge.java` 与 `libsolotalk_ort.so` → 从桌面工程模型目录打包 `resources/vosk-model.zip`、`resources/bge.zip` → 生成 `buildozer.spec` → 运行 `buildozer android debug` → 按 `readelf NEEDED` 依赖闭包裁剪未使用的 Qt 库（Quick/QML/Charts/Designer/FFmpeg 等）→ 输出 APK。

默认输出：`android/dist/SoloTalk-desktopui-arm64-v8a-slim-debug.apk`（约 262 MB）。完整构建日志在 `$SOLOTALK_BUILD_DIR/buildozer.log`。

### 环境要求（默认路径，可用环境变量覆盖）

| 依赖 | 默认路径 / 变量 | 说明 |
|---|---|---|
| Python venv | `~/qt-venv` / `SOLOTALK_VENV` | 装有 buildozer、PySide6（host 端） |
| Android SDK | `~/android-sdk` / `ANDROID_HOME` | 需要 platform android-35 与 build-tools |
| Android NDK | `~/android-ndk-r28c` / `ANDROID_NDK_HOME` | 编译 `ortshim.c` |
| JDK 17 | `/usr/lib/jvm/java-17-openjdk-amd64` / `JAVA_HOME` | 编译 `SoloBridge.java` |
| wheel / AAR 缓存 | `~/android-wheels`、`~/solotalk_deps` | 缺失时脚本自动从 Qt/Maven Central 下载 |
| ORT 头文件 | `~/ort_include/onnxruntime/core/session` | 缺失时回退到 `app/prebuilt/.../libsolotalk_ort.so` |
| 模型目录 | 仓库根的 `vosk-model-small-en-us-0.15/`、`bge-small-en-v1.5/` | 打包 zip 后随 APK 分发 |

其他可覆盖变量：`SOLOTALK_BUILD_DIR`（默认 `~/apps/solotalk`，保留 `.buildozer` 可复用缓存）、`SOLOTALK_OUT_DIR`、`SOLOTALK_WHEEL_DIR`、`SOLOTALK_DEPS_DIR`、`SOLOTALK_ORT_INCLUDE`。

## 目录结构

```
android/
├── build_android.sh          # 一键构建脚本（WSL/Linux）
├── buildozer.spec.in         # buildozer 配置模板（@BUILD_DIR@ 由脚本替换）
├── tools/
│   ├── analyze_qt.py         # 从应用入口沿 readelf NEEDED 计算 Qt 库保留闭包
│   └── trim_qt_libs.py       # 把未使用的 Qt 库移入备份目录（可回滚）
└── app/                      # 同步到构建目录的应用源码（不动桌面版 master）
    ├── main.py               # Android 入口（权限、运行时解压、主题）
    ├── PyQt5/                # PyQt5 → PySide6 兼容层
    ├── solotalk/             # 电脑版原版 UI + Android 平台模块
    ├── mobile/               # 音频录制/播放、Java 桥接、ONNX 嵌入、资源解压
    ├── deployment/recipes/   # 定制的 PySide6 / shiboken6 python-for-android 配方
    ├── native/ortshim.c      # ONNX Runtime C API 薄封装（libsolotalk_ort.so）
    ├── java/org/solotalk/SoloBridge.java
    ├── prebuilt/             # NDK r30 libc++_shared.so、libsolotalk_ort.so 兜底
    ├── resources/packages/   # 内置示例题目包 .solo
    ├── material/             # 提示音
    └── icon.ico
```

`android/app/` 不包含大的模型 zip、wheel/AAR 解出的原生库和 jar（构建时现取，见上表）；`android/dist/` 与 `android_build/` 均已忽略。

## 已知限制

- Android 端禁用 QtTextToSpeech 系统朗读回退（其原生插件在本环境下调用会触发 JNI 崩溃），未命中离线音频缓存的文本静默跳过，不影响作答与批改。
- 仅支持 arm64-v8a；`debug` 签名，用于真机侧载测试。
- 首次在干净目录重新编译 PySide6 配方后，配方会把整套 Qt 库拷入 `libs_collections`；构建脚本在打包前后都会检查并裁掉多余库，必要时自动二次打包。
