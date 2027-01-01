# 本地语音

2026-10-31：已独立完成角色对白续训候选，正式声音仍采用用户已确认的配置。角色来源经 `staging_20261020/merge_report.json` 核对，筛除博物馆讲解及未通过质量检查的片段；当前训练集 35 条／约 2.27 分钟、6 条仅本轮留出，均不构成从未见过的独立历史测试。续训模型与对照 WAV 位于本机 G 盘和 D 盘本轮归档，语气自然度需试听，不能由 ASR 或损失值替代。

本机旧 GPT 训练器先创建学习率 0.01 的优化器，后续调度又锁定 `lr_end`。`scripts/gptsovits_train_wrapper.py` 现从首次更新即设置配置中的 `lr_init`；可用 `finetune_tts.py --s1-learning-rate 0.00005` 将初始／峰值／终值统一。S4 独立实验以实际固定 5e-5 完成 4 轮，沿用原角色参考和 v2ProPlus 声学模型，不重新引入滤波／波形变速。原训练候选 E2/E4 与 S4 分开保存，均尚未自动替换正式声音。

梅梅使用 GPT-SoVITS 合成角色语音，使用 SenseVoiceSmall 识别语音输入。
桌面通过本地 TTS 适配器接入语气、停顿、音频检查和重试，支持自动朗读与重播。

## 服务

| 端口 | 服务 |
| --- | --- |
| 9880 | GPT-SoVITS API，经 `voice/gptsovits_local_api.py` 保护 |
| 9881 | `voice/tts_server.py`，兼容 `/v1/audio/speech` |
| 9882 | `voice/asr_server.py`，本地语音识别 |

应用和语音环境分开维护。GPT-SoVITS 按其官方要求安装模型、PyTorch 与 CUDA；
SenseVoice 所需模型由本机语音环境准备。启动参数和路径集中在 `启动语音.ps1`，应按本机目录填写。
安全包装器从 GPT-SoVITS 的项目目录运行，保留上游模型加载与推理实现。

## 使用阮·梅角色语音

> **语音素材仅供个人学习与研究使用，严禁任何商业及盈利用途，使用后果自负。** 使用前请阅读 [DISCLAIMER.md](DISCLAIMER.md)。

仓库自带参考音频（`voice/ref/`）和桌宠的 54 条生成语音；角色 GPT 权重不在仓库中，目前也没有公开下载；没有权重时，文字聊天和其他功能不受影响。

1. 按 [GPT-SoVITS 官方说明](https://github.com/RVC-Boss/GPT-SoVITS) 安装 GPT-SoVITS（含 PyTorch / CUDA），并下载官方预训练模型，确认 `GPT_SoVITS/pretrained_models/v2Pro/s2Gv2ProPlus.pth` 存在。
2. 把自己保存的权重备份 `ruanmei_refine_20261027-e10.ckpt` 放到 GPT-SoVITS 目录下的 `GPT_weights_v2/`。
   SHA256：`059c99b8cafd12075c925ae7685f3531b556c8e267f31a4ab0ea7ce76ebc1780`
3. 复制 `voice/voices.example.json` 为 `voice/voices.json`。模板已填好仓库自带参考音频的相对路径和逐字转写，相对路径按项目根目录解析，不需要修改。
4. 打开 `启动语音.ps1`，把开头的 `$GsRoot`（GPT-SoVITS 目录）、`$GsPython`（GPT-SoVITS 环境的 python.exe）、`$AdPython`（梅梅应用环境的 python.exe）改成本机路径，然后运行它启动语音服务。

| 文件 | 说明 | SHA256 |
| --- | --- | --- |
| `voice/ref/ruanmei_warm.wav` | 平静 / 柔和语气参考 | `7fc6699916f5515be84e5972d8195dafe14604c364a671116ea153b21151204a` |
| `voice/ref/ruanmei_wry_c.wav` | 克制调侃语气参考 | `7815299a0218d8c4168743b9fb56db676f66c3ce082998778602f25f6da61f0b` |

合成语音由本地模型生成，不是官方录音，也不代表配音演员本人。

## 音色与节奏

`voice/voices.json` 中设置参考音频及逐字一致的转写。
`calm`、`warm`、`wry` 可分别绑定不同参考，以形成平静、柔和和克制调侃的语气。
换用其他参考音频时，路径可以写绝对路径，或写相对于项目根目录的路径。

- `speed_mode: native` 使用模型原生语速；`speed` 控制节奏。
- `role_sentences` 保留句意和引号，将短开头与相邻内容一起生成。
- `fragment_interval` 控制模型分段留白，前端按标点衔接播放并保留重播节奏。
- `pause_padding_seconds` 可在已有可靠停顿处补静音；`opening_pause_seconds` 用于称呼后的留白。
- `post_filter` 为空可关闭可选外部滤镜。插静音保持原有语音采样，不进行逐字机械切分。

适配器检查损坏、近乎静音、严重削波和明显截断的 WAV；异常会重试。
这些检查不能替代音色、发音、语气和自然度的试听。固定 seed 也不保证不同进程生成的音频完全一致。

训练工具为 `scripts/finetune_tts.py`，不同实验应使用独立名称并保留原权重。
可替代的 IndexTTS 后端由 `voice/index_tts_backend.py` 接入，不是默认语音的必需组件。

## 中英文朗读

适配器仅修改送入语音模型的文本，聊天正文和曲目元数据保持原样。
QQ 音乐/QQMusic 使用中文约定读法；括号中的 Live 版本标签读为“现场版”，真正的英文歌名与句子保留英文。
已知字母缩写按字母读。可在音色配置中用 `pronunciation_overrides` 添加专名读法，如 `{"ExampleApp":"Example App"}`。
中文与英文混合时使用 `zh`，纯英文使用 `en`；纯中文保留既有语言路径和音色参数。
短英文歌名保留在中文句意中；完整英文句或较长英文分句单独走 `en`，再用短留白衔接。
两部分沿用同一角色参考、权重、原生速度和 seed，只拼接 PCM 与静音，不使用另一人的音色或外部变速滤波。
前端按完整单词切块。混合语音仍需检查各语言部分是否读全；总时长正常不能证明没有漏读英文。
本机上游 `all_zh` 实现本来就会保留识别到的英文，所以不能把切换语言参数当作英文质量保证。

英文发音还取决于语义模型、声学模型、发音词典以及参考与训练素材。
如需进一步改善英文韵律，应收集同一配音者、符合所选角色音色且逐字对齐的干净英文原音，分出未参与训练的英文与中文验收句，
在独立实验中做双语微调，与现有组合试听后再决定是否替换。中文素材续训不能替代英文覆盖，合成成功与 ASR 识别正确也不代表自然。
# D1 英文路线（2026-10-28）

后续用户选择 U1 改善 you：配置 `you_profile="u1"` 时，含独立单词 you 的英文句使用同一角色音色特征（xvector-only）生成英文，再以原 warm/v2ProPlus 重建，native speed=0.75；其他句保留 D1 的 ICL/native 0.90。保留原英语音素 `Y UW1`；未采用 U3 的 for 弱读改动。your、YouTube、you're/you’re 不会触发。选择按句进行，所以 Take your time. 仍走 D1。更改配置后重启 9881 适配器以清除旧进程和内存缓存。

用户选定英文 D1：Qwen3-TTS 0.6B Base ICL、原 warm 参考、逐句英文、temperature=0.9、seed=20261028，再提取语音内容 token，以当前 v2ProPlus/warm 参考在 CPU 重建，模型内部 speed=0.90。保留首句留白和末尾，句间按约 0.67 秒衔接，不做外部变速或滤波。原中文模型和 voices.json 参数不变。

适配器按 `voice/english.local.json` 启用，仅匹配原 warm 参考的独立英文 WAV 片段；短嵌入英文标题、其他参考和格式沿用原链路。完整英文片段包括现有中英混合分段器识别出的部分。回退只说明仍可发声，不能视为仍使用 D1 音质。

英文进程按需启动；首次加载较慢，内存缓存最近16条结果，空闲45秒释放模型权重，保留已导入的运行库以减少下次等待。显存不足、组件缺失或推理失败会记录日志并回退 GPT-SoVITS，失败冷却60秒。新进程预先限制 BLAS/OpenMP 线程，并在创建输入读取线程前初始化数值库，避免本机曾出现的 NumPy 导入停滞。诊断在 `/healthz` 的 english 字段及 `logs/english-worker.log`。

试听选择仅覆盖样例；新文本仍可能有口音、韵律或音色偏差。本轮是接入与推理参数调整，没有训练权重。

# 柔化高频（2026-12-28）

用户试听后选定 D1：音色模型、参考音频、语速、停顿都不变，只把 2.5kHz 以上的高频逐渐压低，4.5kHz 起压满 3.5 dB，减轻发干发涩。
由 `voices.json` 的 `high_soften_db` 控制，设为 0 即关闭；改后重启 9881 适配器。只处理含中文的 WAV，处理失败时使用原始音频。
这一步不变速、不降噪，与 10 月已停用的后处理链（`post_filter`、`speed_mode=post`）无关。改动前的文件在 `work/voice-soften-20261228/before`。

# 按语气微调音调（2026-12-28）

用户试听后选定 F1：句内起伏不动，只按语气把整段升降最多 0.6 个半音（打趣 +0.6、开心 +0.35、关心 +0.2、安抚 -0.2、道歉/低落 -0.4、平静不变）。放大句内起伏的 E 组被否定，不要再加。
语气由 `voice/mood_pitch.py` 按文字规则判断，拿不准归平静；`mood_pitch_client.py` 按需启动 `mood_pitch_worker.py`（TD-PSOLA，保留音色和长度），空闲 30 分钟退出，失败或超时使用原始音频。
开关是 `voices.json` 的 `mood_pitch.enabled`，改后重启 9881 适配器。日志 `logs/mood-pitch.log`，改动前的文件在 `work/voice-mood-20261228/before`。
