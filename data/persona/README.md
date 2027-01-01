# 人设训练与验收数据

本目录保存阮·梅回答习惯训练所需的最小、可追溯数据集，以及封存的验收题。

- `corpus_v1.jsonl`：逐条带出处的人物原文、行为母句和事实卡。
- `holdout_v1.jsonl`：封存的 40 道验收题。验收前不得进入训练集，也不得把参考答案给被训模型。
- `voice_holdout_v1.jsonl`：15 条语音验收台词，研究说明／日常关怀／克制调侃各 5 条。
- `sources_v1.json`：来源清单、版本与访问状态。
- `system_blind_v1.txt` / `system_blind_v2.txt`：训练行与盲评 `run` 共用的 system。只有身份与语气，不含官方事实、亲历或成稿示例；两边读同一份文件，训练前后才可比。v17 起使用 `system_blind_v2.txt`，v1 只服务旧清单；实际文件以训练清单和 `check-system` 为准。
- `build/`：由 `scripts/persona_dataset.py` 生成的训练集、清单与哈希，不手工编辑。
  - `train_dialogue_v1.jsonl`：45 条人称与行为训练对话（指令式）。
  - `train_official_v1.jsonl`：官方角色故事 4 节 + 已核验世界观 11 条，续写式纯文本，交给 `train_qlora.py --data2`。训练脚本会把每行包成「中性资料指令 + 原文作为回答」，因此不会关闭回答段掩码；实际口径见训练输出目录的 `run_meta.json`。
  - `official_audit_v1.json`：封存问句和完整参考原文触发拦截，标点归一后的短句同样检查。`reference_exposure` 记录部分文字重合，供复核。

约束：

1. 训练对话与验收集按 `scene_id` 分组，同一场景只能用于一侧。官方知识以资料文本训练，可以覆盖同一主题。封存题面与完整参考原文不得进入官方训练文本。
2. 验收题的 `prompt` 与 `known_facts` 不包含参考答案原句；评分时才解锁 `reference_ids`。`known_facts` 是答案要点，`persona_eval.py run` 默认不发给模型，只有 `--with-facts` 语气对照才发。
3. 官方原文作为风格与事实依据。基础世界观摘要来自 `data/world_lore.json`，已核验的扩充资料通过 `--official-supplement` 指定，每条附来源和原文位置。
4. 训练与盲评使用同一份 system。执行 `persona_eval.py check-system --manifest <训练清单>`，默认核对所选清单记录的提示文件。实际盲评使用另一份文件时，用 `--system-file` 指定以检查指纹。改变训练提示后需重新 `build` 并重训。
5. 新旧偏好只认盲听：`persona_eval.py ab` 把两版随机分到 A/B，评审填 `prefer=A/B/tie`，`ab-score` 解盲后 `score --ab-preferences` 才算 `new_wins`。评分表里不填 `preference`，否则评审必须先知道哪份是新版。
6. 语音 A/B 的合成前提写在 `voice/synthesis_conditions.json`：同一参考音频、同一采样参数、只有 TTS 配置不同；缺项时 `voice_ab_eval.py ab` 拒绝运行，没做 loudnorm 的 A/B 不能计分。
7. 训练产物只在本机使用，不发布、不推送。
8. 训练清单默认 `--val-split 0`：验收数据另有封存集，不从训练集里再切验证集。实际训练条数、prompt 掩码开关与官方资料是否包成对话，以输出目录的 `run_meta.json` 为准，不靠参数字面推断。
9. `run_meta.json` 在训练前先写 `completed=false`，adapter 落盘后才覆盖成 `completed=true` 并附上 adapter 文件哈希与大小。验收的 `score --run-meta` 与 `check-training` 只认这份记录：`completed=true`、`official_rows>0`、`prompt_masked=true`、`official_as_chat=true`、`val_rows=0`、`train_rows` 与清单 `training_plan` 一致，且 `data_sha256`/`data2_sha256` 等于清单 `outputs`/`official.sha256`，缺一项就不判通过。只改 JSON 里的布尔值骗不过 adapter 哈希核对；同名、同条数、不同内容的另一份 build 也骗不过输入哈希。
10. 反馈重写样本（`persona_feedback.py review` 的产出）默认从 `work/persona-20261112/feedback/train_feedback_v1.jsonl` 加载，也可用 `--feedback` 指定。样本使用本次训练的 system，回答以「亲爱的」开头，且须通过标点、场景和泄漏检查。文件哈希记录在清单中，缺少反馈文件时按 0 条处理。
11. 通过 `build --extra-drills data/persona/drills_grounding_v1.jsonl` 加入独立情景练习。新增练习和现有样本一同经过场景隔离、重复与泄漏检查，清单记录路径与指纹，`verify` 使用该文件重建。
11. 验收的回答必须绑定到「哪份权重、哪次运行」：`persona_eval.py run --adapter <训练输出>/adapter` 把 adapter 指纹写进每条首答，`lock` 提到顶层；`ab` 把两侧回答指纹与 `prompt_mode/system/adapter` 封存进 `ab_key.json`，`ab-score` 带进 `ab_preferences.json`。`score` 要求 `sides.new` 就是这批锁定首答（`ab_aligned`），且首答 adapter 指纹等于 `run_meta` 记录的训练 adapter（`adapter_aligned`）；还要求 `sides.old` 与 `sides.new` 的 adapter 指纹不同，同权重两侧只是采样噪声。缺任一项 `acceptance_valid=false`。这能挡住「A/B 用 runtime 答案、评分用 blind 首答」「训练跑的是 A、被评的是未套 adapter 的基座」和「新旧两侧其实是同一份权重」。
12. 验收还必须绑定「答的是哪组题、由哪个模型答」：`prepare` 把 40 题题面写进 `sealed_references_v1.json`；`lock` 默认读首答同目录的 `blind_questions_v1.jsonl` 逐条核对题面，并把 `questions_sha256`、`model`、`endpoint` 写进锁定文件；`score` 要求首答题面与封存题面逐条相等、整批首答只来自一个 `model`/`endpoint`，且 `ab_key.json` 的 `sides.new` 也是同一个模型与端点。id 齐全但问法被改过的另一份 40 题文件、或 35 条本地 + 5 条云端拼成的一批，都不能再算作本组验收。
13. A/B 的两侧只允许 adapter（权重）不同：`sides.old` 与 `sides.new` 的 `model` 和 `endpoint` 必须相同，否则 `ab_aligned=false`、不判通过。旧版一侧换成云端模型或另一个服务地址时，`new_wins` 混入了换基座/换服务的差异，不能归因于训练。
14. 验收报告只覆盖清单登记的知识范围：`knowledge_scope` 记录角色故事节数与世界观条目数，并注明来源清单自述「不是完整世界观数据库」。即使全部通过，也不能据此声称「完整世界观已训练」。要扩大范围必须先补数据、重新 `build` 与训练。
