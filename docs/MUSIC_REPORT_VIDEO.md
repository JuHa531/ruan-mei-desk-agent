# 音乐、实验报告、卡点视频（2026-12-22）

## 音乐（app/music_match.py、app/qqmusic_ui.py）
- 依据：QQ音乐窗口里的「最近播放」前 60 首、「喜欢」前 40 首（每 3 天最多读一次，约 30–60 秒），加上 data/听歌记录.json。
- 相似歌曲、流派、语种、节奏来自 QQ音乐网页服务（非公开承诺的接口，可能变），只发送歌名歌手；缓存在 data/曲库缓存.json。
- 点播按「歌名 + 歌手」在结果页选行再双击（窗口消息，不动鼠标），放错歌手不算成功。界面改版时先看 rows_from。
- 换歌时判断听完（≥80%）或切掉（<50%），影响以后的权重。
## 实验报告（app/lab_report.py、app/web_lookup.py）
- 联网用 DeepSeek 的 Search/Fetch，0.005 元一次，每月 2 元封顶（MONTH_LIMIT），记在 data/联网用量.json；只能打开搜到的或用户给的网址。
- 计算走 lab_calc；表格里来路不明的数字先退回一次，再有就标黄。参考资料只收本次真的查到的网址。
- 画图用 sys.base_prefix 里的 matplotlib。
## 卡点视频（app/beatcut.py）
- 产出：工作目录里的预览 mp4 + 剪映草稿文件夹里的新工程；不改已有工程。2026-12-22 用剪映 8.9.0.13361 实际打开过。
- 用户没点名、也没确认过的素材和音乐不会用。素材按原路径引用。加密音乐（mflac/mgg 等）不支持。
- 测试：scripts/test_music_match.py、test_lab_report.py、test_beatcut.py。
