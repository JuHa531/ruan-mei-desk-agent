# 说话层：DS 草稿 + 本地模型说话（2026-12-15 起）

## 运行时路径（app 实际在用）
1. 路由、检索原文卡片同前；云端模型（DeepSeek）写出**只管内容**的草稿：system 由 `compose_chat_system(draft_mode=True)` 拼出，开头是 `voice_stage.DRAFT_PROMPT`（与 `scripts/voice_data_gen.py` 生成训练草稿用的是同一个常量），口吻类指引不放；往事原句用 `family_anchor.plain_anchor_note`（不带 [S#]、不要求标号）。草稿进说话层前由 `voice_stage.strip_markers` 剥掉 [S#]/〔〕；回复里出现编号标记判 `leak:cite`。
2. 知识题/错误前提：草稿带卡片外专名或编号时，请 DS 重答一次（只换草稿，不改写）。
3. `app/voice_stage.py`：本地模型拿「前面的对话 + 对方的话 + 草稿 + 原文卡片」用阮·梅的口吻重说。r177 起改为**逐句对齐**：草稿按句编成 ①②…（`numbered_draft`，含代码块的草稿不切），提示要求按顺序逐句换口吻、句数相同（可合并相邻两句）、不新增句子、首句的「我」的态度保留、不从卡片搬句子、输出不带编号。
4. 通用检查 `voice_stage.problems()`：专名丢失/新增、编号丢失/新增、开头否定被改掉、长度塌缩、来源/出戏泄漏、占位符、客服收尾、英文；r174 加知道/不知道极性、角色代词；r177 加「不加内容」类：`kin_added/kin_lost`（亲属与人物称谓换人或丢失，同义词算同一人，回复用他/她指代不判丢失）、`card_added`（回复里 ≥6 字的卡片片段，草稿和问题都没有，且带来 ≥4 个非虚词新二字组）、`stance_lost`（草稿首句是「我」的看法，回复前两句没有）、`leak:开发者/玩家/游戏…`（现实制作层用词）、`cute`（喵/~/嘿嘿等）、`leak:numbered`（句子编号）。在 holdout_v2 的 v1 本地回复上误报 0/210（`test-logs/r177w/measure_checks.py`）。不通过 → 带提示重说一次 → 仍不通过用草稿。
5. 旧的人设复核、删句、换原句、编号修正、拼接原句、final_invariants 改写链路在这条路径上不走。
6. 电脑操作/工具任务（`persona_mode=False`）和离线配置（provider=local）不经过说话层。只要代码、没明确要求保存/运行/新建/打开文件的请求（`agent_server.is_code_writing_request`）不算电脑操作：规则分类和云端路由都改判为 writing_request，走说话层、在回复里给代码。

配置：`data/voice_stage.json`（`enabled`、`model`、温度等）；测试时可用环境变量 `MEIMEI_VOICE_STAGE_CONFIG` 指向另一份配置。
日志：app 输出 `[说话层] 第N次 X.XXs 问题=...`、`[说话层] 采用=local|draft 耗时=...`；每轮耗时另记 `logs/voice_stage.jsonl`（不含对话文本）。

## 训练数据
- 规则（Claude 写，只进生成提示，不进训练集）：`data/voice_gen/style_guide.md`、`data/voice_gen/demos_claude.json`。
- 生成（DeepSeek，关思考，usage 记 `call_type=datagen`）：
  `python scripts/voice_data_gen.py questions --run RUN --plan pilot|full --wait-offpeak`
  `python scripts/voice_data_gen.py samples --run RUN --workers 4 --wait-offpeak`
- 过滤/抽查/导出：
  `python scripts/voice_data_filter.py filter --run RUN` → filtered / rejected / spot_NN.txt / summary.json
  `python scripts/voice_data_filter.py apply-spot --run RUN --bad bad.txt`（每行「编号 原因代号」）
  `python scripts/voice_data_filter.py export --run RUN [--run RUN2] --out data/voice_train/train.jsonl`（按对话 id 留 10% holdout 到 RUN/holdout.jsonl）
- r172 起：export 可加 `--exclude-ids FILE`（每行一个编号，可带 `HOLDOUT:`）、`--exclude-hashes FILE`（封存题问题 sha256；测试用 `python scripts/voice_data_filter.py hash --questions 题目.jsonl` 生成，编写方只拿哈希）、`--recheck`（旧 run 按当前过滤规则重查）。训练专用过滤（不进运行时守门）：oow/拉丁词不再因问题里出现而豁免、offer_after_refusal、no_opening_stance、invite_close。
- 训练样本格式与推理一致：`voice_stage.build_messages()` + assistant 回复；`meta.author=deepseek`。

## 对照（基座 vs 训练后）
`python scripts/voice_stage_compare.py --set work/voice-data/RUN/holdout.jsonl --models ruanmei-voice:base ruanmei-voice:v1 --out test-logs/voice-compare-v1`
跑前停掉语音服务和其他占显卡的进程（8GB）。

## 语音权重
`启动语音.ps1 -GptWeights refine|persona`（或环境变量 `MEIMEI_GPT_WEIGHTS`），默认 refine（ruanmei_refine_20261027-e10）。A/B 10 句：`work/voice-ab-20261215/{refine-e10,persona-e5}/V01–V10.wav`。

## 训练与接线（建议命令，规划确认后执行）
1. 训练前：停掉 Ollama 中已加载的模型（`ollama stop <名>`）、语音服务（9880/9881/9882）和所有评测；用户桌面程序常驻约 3.9GB 显存，`nvidia-smi` 确认空闲 ≥5GB 再开训。
2. 导出数据：`python scripts/voice_data_filter.py export --run pilot200 --run full1 --out data/voice_train/v1.jsonl`（每个 run 留 10% holdout）。
3. 训练（只学说话方式；输入带卡片和草稿，与推理同格式；只对回复算 loss）：
   `python scripts/run_detached.py start --name train-voice-v1 -- python -X utf8 scripts/train_qlora.py --data data/voice_train/v1.jsonl --out H:/ai/out/voice-v1 --model H:/ai/models/Qwen3-4B-Instruct-2507 --max-seq-length 2048 --epochs 2 --lr 1e-4 --lora-r 16 --val-split 0.05 --save-steps 50 --require-new-out`
   中断后加 `--resume-latest` 续训。
4. 导出：`python scripts/export_gguf.py --adapter H:/ai/out/voice-v1 --base H:/ai/models/Qwen3-4B-Instruct-2507 --outtype f16 --out H:/ai/out/voice-v1/gguf`；**不要用它生成的 Modelfile**（带 `<think>` 模板，是旧混合思考模型用的），改用 `H:/ai/out/voice-base/Modelfile` 同款 ChatML 多消息模板，`ollama create ruanmei-voice:v1 -q q4_K_M -f Modelfile`。
5. 对照：`python scripts/voice_stage_compare.py --set <holdout 合并文件> --models ruanmei-voice:base ruanmei-voice:v1 --out test-logs/voice-compare-v1`。
6. 接线：把 `data/voice_stage.json` 的 `model` 改为 `ruanmei-voice:v1`，重启 app。
