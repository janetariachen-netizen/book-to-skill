# 来源与流程沿革

本技能是对本次书籍转技能实践的原创方法编排，不是某一本书的作者观点，也不是下列仓库的翻版。最初案例是 William Zinsser《On Writing Well》30 周年版 → [Zinsser Write｜清楚写作](https://github.com/janetariachen-netizen/zinsser-write-skill)。

2026-12-08 的实际实践完成了：MOBI 正文提取核对、25 章完整分工阅读与重要图示检查、作者观点/补充方法区分、任务式入口、章节地图、真实仓库文档与五项情景任务测试、一处有证据的小修正及复测、本机安装、GitHub 上传和远端回读。这个案例是起点，不证明该流程已在所有书种上成功。

## 创建规范与公开方法研究

先读取当前环境系统 `skill-creator/SKILL.md` 及其 UI metadata 规范。本机路径不是外部使用者的必需依赖；其他环境须使用其实际可用的创建规范。

以下比较来自同日实际查看的 GitHub 原始 README/SKILL，后续未变化可复用，变化时重新核对。未复制它们的提示词、脚本或书籍材料。

| 原始项目 | 借鉴的能力 | 本流程的选择 |
|---|---|---|
| [virgiliojr94/book-to-skill](https://github.com/virgiliojr94/book-to-skill) | 框架/原则/反模式提取和按需章节组织 | 保留渐进加载；优先按任务执行，不默认长摘要与固定章节预算。查看 SKILL 文件 blob：`cdeaeecb66e085bfc6a4ecc3dfc16a873e87ba92`。 |
| [CtoBeppa/bookragskill](https://github.com/CtoBeppa/bookragskill) | 原文分块、可追溯检索与覆盖检查 | 将可核查原文库留本机，公开包以原创操作设计为主；需要原文检索时明确私有依赖。查看 SKILL 文件 blob：`40a14213c843347cb01c346218229b780f524255`。 |
| [qianquandong/book80-skill](https://github.com/qianquandong/book80-skill) | 稳定定位、作者主张/分析区分与跨章综合 | 保留归属和关系，摘要层次用于理解目标时才采用，不能替代全书阅读与行为验证。查看 SKILL 文件 blob：`5159b0dba7dd3dfcf1c621e619f42d54427d6489`。 |

本流程新增的组合：正文覆盖与恢复记录、按实际任务转换的规则卡、实际产物验证、安装/远端状态分离、基于观察的优化记录和回归用例。它们属于原创流程设计，不归给 Zinsser 或上述项目作者。

提取 helper 是为重复本机操作编写的独立标准库工具；格式支持以其帮助和实际测试为准。工具不是通读证明，也不承担语义来源验证。第三方书籍的权利不因本技能采用开源许可而改变。
