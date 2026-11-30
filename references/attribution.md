# 引用来源与许可

CVD 本体的规则、脚本、卡库索引与三引擎实测记录均为本项目原创。以下文档在**方法层面**参考了外部项目，已按 CVD 的骨架与流程重新组织中文表述，**未复制其实现代码、未引入其目录结构、不产生运行时依赖**。

## 外部方法来源

| CVD 文件 | 来源 | 快照 commit | 采用形态 |
|---|---|---|---|
| `references/meaning-to-motion.md` | [fy-code-animation](https://github.com/Akillll-DuoHe/fy-code-animation) `modules/meaning.md` | `d9a545a` | 改写：关系→动作映射表，删去任务卡语境，接入六位骨架 |
| `references/music-and-sound.md` | [fy-code-animation](https://github.com/Akillll-DuoHe/fy-code-animation) `modules/music.md`、`recipes/music-and-sound.md` | `d9a545a` | 改写：保留四案差异、时间窗、混音原则；删除 ACE-Step 脚本与模板依赖，改为可选工具表 |
| `references/style-to-card.md` | [fy-code-animation](https://github.com/Akillll-DuoHe/fy-code-animation) `modules/style.md` | `d9a545a` | 改写：画风六项→CVD 卡参数；删除 341 风格库依赖 |

## 上游许可

fy-code-animation 的许可为「使用与分享说明」：免费使用、免费分享，**不得重新包装成付费课程、付费 skill 或其他收费资料出售**；其中第三方内容（Renoise MIT、LottieFiles MIT、Charlie Hills MIT、klsoen MIT、HeyGen Apache-2.0）保留各自原许可。

CVD 对这些内容的使用方式：**只借鉴方法论并重写表述，不复制原文件、不打包原素材、不把 CVD 作为 fy 的分发载体**。若未来 CVD 商用或收费，需重新评估这三份文档的署名义与许可边界。

## 明确未采用

- fy 的 `implementations/`（TSX/MJS 组件）——与 CVD「不手写组件、只套卡 + 外挂 mp4」的硬规则冲突
- fy 的 `character/`、`recipes/paper-performance.md` ——与 `person-story-video` 职责重叠
- fy 的 341 风格库——外置、用户自带、许可复杂；CVD 不接入
