# 星瑤AI工坊

本地算力驱动的 AI 漫剧 / 短视频创作与剪辑 Android 应用（v1.9）。界面按「快影」剪辑器风格设计，前端为 WebView 单页应用，后端为 FastAPI + ComfyUI + FFmpeg，全部在本机运行，不依赖云端付费接口。

> 接手维护请看 **[交接文档 HANDOVER.md](HANDOVER.md)**（含本机模型路径、接口清单、数据持久化、构建与 GitHub 同步流程、排坑记录与后续待办）。

## 功能

- **首页**：AI生成 / 开始剪辑 两个入口；本地草稿只展示真实成片与剪辑中工程，可按「全部 / 剪辑中 / 已成片」筛选。
- **真剪辑**：导入视频后自动按 ~3 秒分段，支持分割、删除、前移、后移、复制、原声开关、逐段字幕编辑；播放头与时间轴映射到原视频真实时间；每步操作自动保存草稿，下次打开可继续编辑。
- **一键导出**：本机 FFmpeg 按片段裁剪拼接、烧录白字黑描边字幕、保留原声（可关闭）并与逐段克隆配音混音，导出后自动成为「已成片」草稿。
- **人物形象库**：内置「小八 · 蓝发女仆鲸鱼娘」参考图，支持自建角色（名称、外观描述、英文提示词、标签、参考图）；选用后自动带入设定，有参考图时走 SD1.5 img2img（denoise 0.55）生成关键帧，保持五官与服装一致。
- **AI 重绘**：用当前分镜台词调用本机 SD1.5 动漫文生图/图生图 + Wan2.1 VACE 图生视频生成日漫质感镜头。
- **克隆配音 / 自动字幕**：可接入本机 CosyVoice2 零样本音色克隆与 whisper-small 语音识别；音色页「+ 新增」填写音色名后，录制 / 从视频提取 / 导入本地音频均可注册新克隆音色（自动校验音频有效性）。

## 目录结构

```
app/
  android/
    AndroidManifest.xml          包名 com.animefactory，minSdk 24 / targetSdk 30
    res/values/strings.xml       应用名「星瑤AI工坊」
    src/com/animefactory/MainActivity.java   WebView、文件选择、下载与返回键桥接
    assets/app.html              完整前端界面（首页 / 剪辑器 / 弹窗）
    assets/cover0.jpg ~ cover2.jpg  内置缩略图
  backend/
    main.py                      FastAPI 接口（/health /jobs /voices /tts/speak /asr /drafts/*）
    pipeline.py                  AI 生成任务编排与显存串行调度
    comfy_client.py              ComfyUI API 客户端
    media.py                     TTS / 字幕烧录 / 混音 / 视频拼接
    drafts_store.py              草稿持久化与 FFmpeg 真剪辑导出
    characters_store.py          人物形象库持久化与参考图归一化
    local_ai.py                  CosyVoice2 / whisper-small 桥接
    asr_worker.py / clone_once_worker.py  独立子进程推理脚本
    config.py                    低显存参数与可执行文件路径
    workflows/*.json             ComfyUI 低显存工作流（文生图 / 人物参考图 img2img / Wan VACE）
  build_apk.py                   aapt2 + javac + d8 + zipalign + apksigner 打包脚本
  start_all.bat                  一键启动 ComfyUI 与后端
  download_models.py             从 ModelScope 下载最小开源模型集
  星瑤AI工坊.apk                 已签名的 v1.9 安装包
samples/                         三段效果样片
```

## 快速开始

### 1. 安装 APK

直接安装 `app/星瑤AI工坊.apk`（Android 7.0+）。`start_all.bat` 启动时会打印手机应填的后端地址（如 `http://172.20.10.9:8000`）；首次打开应用进入「我的 → 后端与算力设置」填入该地址即可（手机与电脑需在同一 Wi-Fi / 热点下；模拟器用 `http://10.0.2.2:8000`）。`/health` 也会返回 `suggested_backend` 供界面提示。

### 2. 启动本机后端

需要 Python 3.10+、FFmpeg、ComfyUI（自带 `python_embeded`）。本机 6GB 显存（如 RTX 3050）推荐按 672×384 / 12 steps 运行：

```bash
# 1) 下载 ComfyUI Windows Portable 与最小模型集
python app/download_models.py "<ComfyUI>/models 目录"

# 2) 安装后端依赖
pip install fastapi uvicorn httpx python-multipart imageio-ffmpeg edge-tts

# 3) 启动 ComfyUI（8188）与 API 后端（8000）
app/start_all.bat
```

检查 `http://127.0.0.1:8000/health` 返回 `{"api":"ok", ...}` 即可。

### 3. 可选：克隆配音与自动字幕

后端通过环境变量定位你已有的 CosyVoice2 / whisper-small 环境：

| 环境变量 | 说明 |
| --- | --- |
| `CLONE_ROOT` | 含 `venv/Scripts/python.exe`、`server.py`、`models/CosyVoice2-0.5B`、`models/whisper-small` 的目录 |
| `REF_XIAOBA` | 内置「小八」克隆音色的参考 WAV 路径 |
| `FFMPEG_EXE` | FFmpeg 可执行文件（默认自动从 PATH 或 imageio_ffmpeg 查找） |
| `COMFYUI_URL` | ComfyUI 地址，默认 `http://127.0.0.1:8188` |

由于 6GB 显存限制，ComfyUI 与 CosyVoice2 由后端串行调度：先释放 ComfyUI 显存，再按需启动克隆引擎，合成完毕自动退出。

### 4. 从源码重建 APK

准备 Android SDK（含 `build-tools/34.0.0` 与 `platforms/android-35`）和 JDK：

```bash
set ANDROID_SDK=D:\path\to\android-sdk
set JAVA_HOME=C:\path\to\jdk
python app/build_apk.py
```

脚本会编译资源与 Java、生成 `classes.dex`、对 `resources.arsc` 做不压缩并 4 字节对齐，最后使用 v1/v2/v3 签名输出 `app/星瑤AI工坊.apk`。发布用的签名密钥由脚本在本地生成，不纳入仓库。

## 样片

- `samples/style_sample_10s.mp4`：10 秒日漫风格试片
- `samples/AnimeFactory_local_sample.mp4`：本机 SD1.5 + Wan VACE 生成成片
- `samples/AnimeFactory_clone_sample.mp4`：带「小八」克隆配音的成片

## 说明

- 模型权重与第三方引擎（ComfyUI、CosyVoice2、whisper）不随仓库分发，请按各自许可证自行获取。
- 本仓库仅包含后端源码、Android 源码、构建脚本、已签名安装包与样片，不含任何 API Key、签名私钥或个人数据。
