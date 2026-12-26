# 星瑤AI工坊 · 项目交接文档

> 版本：v1.9（2026-12-26）｜维护者：YVMENGXINGYAO｜仓库：`YVMENGXINGYAO/xingyao-ai-studio`

## 1. 一句话概况

「星瑤AI工坊」是一套跑在本机 PC 上的 AI 漫剧/短视频创作系统：Android 端为快影风格的 WebView 剪辑器，PC 端为 FastAPI + ComfyUI + FFmpeg + 本机 CosyVoice2/whisper-small。支持真剪辑、本地草稿、人物形象库、克隆配音、自动字幕与 SD1.5/Wan2.1 日漫视频生成，全程免费自建，不依赖云端付费接口。

## 2. 交付物与目录

| 位置 | 内容 |
| --- | --- |
| GitHub 仓库 | `https://github.com/YVMENGXINGYAO/xingyao-ai-studio`（公开，main 分支） |
| GitHub Release | `https://github.com/YVMENGXINGYAO/xingyao-ai-studio/releases`（每版附 APK） |
| 本地工作区 | `C:/Users/20755/WorkBuddy/2026-12-26-08-11-46/` |
| 本机成品 APK | `app/星瑤AI工坊.apk`（v1.9，139917 字节） |
| 发布源目录 | `release/xingyao-ai-studio/`（与 GitHub 仓库内容一致） |
| 样片 | 工作区根 `style_sample_10s.mp4`、`AnimeFactory_local_sample.mp4`、`AnimeFactory_clone_sample.mp4`；仓库 `samples/` |
| 交接文档 | 本文件，仓库根目录与工作区根目录各一份 |

**关键约束**：包名 `com.animefactory`、签名证书 SHA-256 `2deaf8bdd1b9c4a95ac6f0aca4fdc545c5297cb5325bc161f2d51b60a1f02a03` 与 `app/out/release.keystore` 不能更换，否则手机端无法覆盖安装、草稿数据会隔离。

## 3. 本机运行环境（现网状态）

- 显卡：RTX 3050 6GB；ComfyUI 以 `--lowvram --reserve-vram 1.0` 运行。
- ComfyUI：`app/comfy/ComfyUI_windows_portable/`，端口 `8188`，版本 0.50.0，带 `ComfyUI-GGUF` 插件。
- 后端 Python：`python`（3.13.12），依赖 `fastapi uvicorn httpx python-multipart imageio-ffmpeg edge-tts`，端口 `8000`。
- FFmpeg：`C:/Users/20755/.workbuddy/binaries/python/versions/3.13.12/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe`（由 `config._find_ffmpeg()` 自动探测，可用 `FFMPEG_EXE` 覆盖）。
- TTS/ASR 独立环境：`D:/ai-companion/tools/tts-clone/venv/Scripts/python.exe`，含 CosyVoice2-0.5B、whisper-small、`server.py`（端口 8899），默认「小八」参考音 `D:/xz/小八语音-20261029-2050.wav`。通过 `CLONE_ROOT`、`REF_XIAOBA` 环境变量配置。
- Android 构建：`app/android-sdk/`（build-tools 34.0.0 + platforms/android-35），JDK `C:/Program Files/Java/jdk-25.0.2/`；无 Gradle，直接 aapt2 + javac + d8 + zipalign + apksigner。
- 模型（ComfyUI/models）：`AnythingV5V3_v5PrtRE.safetensors`、`wan2.1_vace_1.3B_fp16.safetensors`（FP8 在线量化，勿用 GGUF 版 VACE，不跟随参考图）、`wan_2.1_vae.safetensors`、`umt5-xxl-encoder-q4_k_m.gguf`。
- 手机连接：同局域网，在应用「我的 → 后端与算力设置」填 `http://<PC局域网IP>:8000`；`start_all.bat` 启动时会打印该地址，`/health` 的 `suggested_backend` 也会给出建议值。真机不能用 `10.0.2.2`（那是模拟器地址）。

## 4. 启动与停止

```bash
# 一键启动 ComfyUI(8188) + 后端(8000)
app/start_all.bat
# 健康检查
curl http://127.0.0.1:8000/health
```

CosyVoice2（8899）不常驻，由后端按需启动；**显存串行原则**：任何 ComfyUI 生成前先确保克隆引擎已停，任何克隆配音前先调 `local_ai.free_comfy()` 释放 ComfyUI 显存，合成后 `local_ai.stop_clone()`。

## 5. 架构与数据流

```
Android WebView (app.html, Bridge)
   │  HTTP JSON / multipart
   ▼
FastAPI (main.py :8000)
   ├─ /jobs ──────────────► pipeline.py ──► ComfyClient ──► ComfyUI :8188
   │                            │  (SD1.5 文生图/图生图 → Wan VACE 图生视频)
   │                            ├─► media.tts() ──► CosyVoice2 :8899 / edge-tts
   │                            └─► media.concat_shots() ──► FFmpeg（拼接/字幕/混音）
   ├─ /drafts/* ──────────► drafts_store.py ──► drafts.json + FFmpeg 真剪辑导出
   ├─ /characters/* ──────► characters_store.py ──► characters.json + characters/*.jpg
   ├─ /tts/* , /voices ───► local_ai.py ──► CosyVoice2 / whisper-small
   └─ /asr ───────────────► asr_worker.py ──► whisper-small
```

## 6. 接口清单

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/health` | 服务、ComfyUI、克隆音色、ASR 状态、`lan_ips` 与 `suggested_backend` |
| POST | `/config/comfy` | 切换 ComfyUI 地址与 local/remote 算力档 |
| GET/POST | `/jobs` | 查询/提交 AI 生成任务（支持 `character_id`、`character_ref`） |
| GET | `/jobs/{id}` | 轮询任务进度 |
| GET | `/drafts` | 剪辑中与已成片草稿列表（含自动扫描 `outputs/*.mp4`） |
| POST | `/drafts/upload` | 上传导入视频并登记草稿 |
| POST | `/drafts/save` | 保存剪辑工程（clips、字幕、配音、静音开关）与片段缩略图 |
| POST | `/drafts/export` | FFmpeg 按片段裁剪拼接 + 烧字幕 + 混原声与克隆配音 |
| GET/DELETE | `/drafts/{id}` | 读取/删除草稿 |
| GET | `/drafts/files/{name}` | 草稿封面与片段缩略图 |
| GET | `/outputs/{name}` | 成片下载 |
| GET | `/characters` | 人物形象列表 |
| POST | `/characters` | 新增人物（multipart：name/description/prompt/tags/ref） |
| PUT/DELETE | `/characters/{id}` | 编辑/删除人物（内置角色不可删） |
| GET | `/characters/files/{name}` | 人物参考图（672×384 JPEG） |
| GET | `/voices` | 可用音色列表 |
| POST | `/tts/clone/start\|stop` | 启停 CosyVoice2 引擎 |
| POST | `/tts/clone` | 录入新克隆音色 |
| POST | `/tts/speak` | 单句试听（默认女声或克隆） |
| POST | `/asr` | whisper-small 识别字幕并生成分镜 |

## 7. 数据持久化

- `app/backend/drafts/drafts.json` + `drafts/files/`：剪辑中工程与已成片索引、封面、片段缩略图。
- `app/backend/characters.json` + `characters/`：人物形象库；参考图统一归一化 672×384 JPEG。
- `app/backend/temp/voices/`：用户自录/导入的克隆音色参考音；`temp/` 下的中间帧与语音为缓存。
- `app/backend/outputs/`：AI 生成与剪辑导出的成片，会被 `/drafts` 自动扫描登记为「已成片」。

## 8. 人物形象库（v1.8 新增）

- **界面**：「我的 → 人物形象库」，以及「AI生成 / 分镜与台词」面板顶部的「人物形象库」选择条；支持选用、编辑、删除自建角色、新增人物（名称、中文外观描述、英文提示词、标签、参考图）。
- **默认角色**：「小八 · 蓝发女仆鲸鱼娘」，参考图取自 `style_sample_10s.mp4` 第 8 秒面部特写（裁掉底部字幕），首次启动自动生成 `characters/ref_whale_maid.jpg`。
- **生成联动**：选用人物后 `state.character` 自动填入描述，提交 `/jobs` 时带 `character_id` 与 `character_ref`；若人物有参考图，`pipeline.py` 上传参考图并改用 `workflows/sd15_anime_ref_6gb.json`（SD1.5 img2img，denoise 0.55，注入 `1:image`/`3:text`/`7:steps`）生成关键帧，再交给 Wan VACE 图生视频，以尽量保持五官与服装一致；无参考图则沿用文生图工作流 + 提示词约束。
- **注意**：SD1.5 img2img 对写实照片与多人合照的一致性有限，建议上传单人脸部/半身清晰日漫图。

## 8.1 v1.9 真机联调修复

- **后端连接**：`MainActivity` 默认 `10.0.2.2` 仅适用于模拟器；真机首次启动连不上时，统一弹出「我的 → 后端与算力设置」引导，`start_all.bat` 打印电脑局域网 IP，`/health` 返回 `lan_ips`/`suggested_backend`；所有请求失败转为中文可操作提示，不再显示 `TypeError: Failed to fetch`。
- **人物参考图上传**：补上 `fileCharRef.onchange` 绑定（此前选择图片后不会进入 `onFileChosen`，一直显示「未选择」），并在保存时显示进度遮罩。
- **音色弹窗**：真实音色（小八、默认女声及自建克隆）排在最前，「+ 新增」放最后；断网时在列表内提示并设置后端入口，不再空白。
- **克隆音色新增**：「+ 新增」弹出音源页时填写音色名（默认自动生成），此流程下「录制音频 / 从视频提取 / 导入本地音频」统一走 `/tts/clone`，不再误走 ASR；后端 `/tts/clone` 用 FFmpeg 校验音频有效性与时长，返回 400 中文错误。
- **Android 文件选择**：`MainActivity` 改用 `FileChooserParams.createIntent()` 尊重 accept 类型，支持 `RECORD_SOUND_ACTION` 录音，返回 URI 增加 `FLAG_GRANT_READ_URI_PERMISSION`，兼容小米文件选择器。
- **分镜与台词**：点「AI生成」自动刷新人物库并默认选中内置角色；新增「清空填写」按钮，可将角色、画风与分镜一键清空后从头填写。

## 9. 构建与 GitHub 同步流程（后续必须遵守）

每次功能改动后按以下顺序收尾：

1. 更新版本号：`AndroidManifest.xml` 的 `versionCode`/`versionName`、`app.html`「我的」页版本号。
2. 更新 `README.md` 与 `HANDOVER.md`（新增接口、数据、坑点、待办）。
3. 校验：`node --check` 前端脚本；`python -m py_compile app/backend/*.py`；`python app/build_apk.py`（自动 zipalign 4 字节对齐 + v1/v2/v3 签名，产出 `app/星瑤AI工坊.apk`）。
4. 同步到 `release/xingyao-ai-studio/`（**不要覆盖该目录中已参数化的 6 个文件**：`build_apk.py`、`download_models.py`、`backend/config.py`、`backend/local_ai.py`、`backend/asr_worker.py`、`backend/clone_once_worker.py`；若这些文件本身有功能改动，需重新做路径参数化）。
5. 在发布目录用原 `app/out/release.keystore` 复现构建一次并提交：
   ```bash
   cd release/xingyao-ai-studio
   git add -A && git commit -m "..."
   git -c http.extraheader="AUTHORIZATION: basic <base64(user:token)>" push origin main
   ```
6. 用 GitHub API 创建对应 tag 的 Release 并上传 `XingYaoAIStudio-vX.Y.apk`（不要用 `gh`，本机未安装；token 不要写入仓库或 `.git/config`）。

## 10. 已知限制与排坑记录

- **小米安装 -124**：`resources.arsc` 必须不压缩且 4 字节对齐（`zipalign -p -f 4`），targetSdk 30，v2/v3 签名齐备。
- **VACE 一致性**：GGUF 版 VACE 不跟随参考图，必须使用官方 `wan2.1_vace_1.3B_fp16.safetensors` + `weight_dtype=fp8_e4m3fn`。
- **分辨率**：640×360 会导致张量 7040/7360 错配，固定 672×384（16 的倍数）。
- **无音轨视频混音**：ComfyUI 输出无音轨，用 `anullsrc` 静音床；配音输入索引按 `len(audio_inputs)//2` 计算。
- **ASR**：whisper-small 对「智械危机」等专有名词可能误识别（曾识别成「制斜危机」）；短音频需补静音切片分段；fp16 输入需按模型 dtype 转换。
- **CosyVoice2**：情绪指令会被串读，只用 `speed` 控语速；并发与显存冲突靠串行调度避免。
- **云端音色**：快影的「帝皇侠/银泉/紫原」等仅为示例，本机离线不可用，已从音色列表移除；真实可用的是「小八」与自建克隆。
- **真机连不上后端**：绝大多数是后端地址仍为 `10.0.2.2` 或手机与电脑不在同一网络；先看「我的」页是否显示「已连接」，再用 `start_all.bat` 打印的地址重新保存。Windows 防火墙首次可能拦截 8000 端口入站，需允许「专用网络」访问。
- **6GB 显存耗时**：本机每镜约 3–4 分钟，建议先 1–2 镜试生成再扩分镜。
- **Windows 路径**：`build_apk.py` 与 `download_models.py` 在仓库版已参数化，本机工作区版仍用绝对路径，二者不要混用。

## 11. 后续跟进清单

- [ ] 人物形象库增加多参考图（不同角度/服装）与面部一致性加权（如 IP-Adapter / LoRA 微调）。
- [ ] 剪辑器增加关键帧变速、转场与贴纸渲染（当前导出支持裁剪拼接、字幕、原声与克隆配音）。
- [ ] 云端算力接入方案（远程 ComfyUI 720p 档已在 `/config/comfy` 预留，需补鉴权与队列）。
- [ ] GitHub Actions 自动构建与 Release 发布（当前为本地脚本 + API 手动同步）。
- [ ] 每次迭代结束后同步更新本文件与仓库，保持交接状态不过期。
