# 卫星导航情报日报 项目路线图

> 今后所有开发以此路线图为准。

## 阶段 1（已完成）：本地内容生产线

每日抓取 arXiv 导航领域论文 → 四大板块（领域大事件 / 高影响力论文 / 新技术New / 开源工具与项目）→ 电台文稿 → GLM TTS 语音合成，Windows 定时任务每日 07:30 自动运行。

模块组成：
- fetch.py 抓取入库（arXiv 三组检索式 + gpsworld RSS + RSSHub 可配置路由）
- process.py AI 打分与五段式学习卡片（glm-5.3-flashx）
- daily_report.py 电台口播文稿生成
- tts.py 语音合成（glm-tts，彤彤音色）
- mix.py 背景音乐混音（2026-12-24 新增：BGM 循环铺满、-20dB、人声结束前 3 秒淡出；素材免版权 CC0，登记于 assets/bgm/CREDITS.md；干声备份为 news_YYYYMMDD_dry.mp3，成品仍为 news_YYYYMMDD.mp3；2026-12-24 升级闪避 ducking——sidechaincompress 由人声侧链触发（detection=rms），说话段 BGM 自动压低、停顿浮起，DUCKING_ENABLED 开关可回退恒定垫底简单版；同日参数深化——ratio 4:1→8:1、threshold 0.03→0.02，说话段闪避加深（实测压 10~16dB，BGM 有效电平约 -44dB 以下），停顿段维持基础音量不变；另引入 .mix_state.json 成品哈希状态防止干声代际叠损）
- main.py 全流程主控（五步：抓取 → 打分 → 文稿 → 语音 → 混音），run_daily.ps1 定时入口

## 阶段 2（待做）：云端迁移到 GitHub Actions

定时触发生产线（北京时间 06:55，对应 GitHub Actions UTC 22:55；2026-12-23 由 07:30 调整为 06:55），产出文稿 md 和音频 mp3 存入仓库，替换本地定时任务前先双跑验证 3-5 天。零成本方案。

## 阶段 3（功能清单，已确认，不可删减）

1. **播客 RSS**——生成标准 RSS feed 供小宇宙订阅，支持倒带/倍速（安卓手机，非苹果设备）
2. **文稿阅读网页**——良好排版，中英对照逐段逐句阅读，托管于 GitHub Pages
3. **长按语境查词**——选中术语后结合上下文和 GNSS/卫星导航领域背景给出解释，不是孤立词典释义；通过 Cloudflare Workers 代理调用 AI 接口隐藏 API Key
