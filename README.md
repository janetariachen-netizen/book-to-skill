# Book to Skill｜书籍转技能

把用户提供的书读透，做成能完成具体任务、能追溯依据、能持续改进的独立 Agent Skill。

调用名：`$book-to-skill`。支持新书转换、继续未完成制作，以及根据实际反馈优化转换流程。用途随书和用户目标决定；多本书先分别制作，不预先合并。入口只放关键流程，按阶段加载参考文件。

## 完整流程

确认用途和创建规范 → 选择适用方案 → 验证提取 → 正文全覆盖阅读 → 将方法变成判断和操作 → 实际使用与修订 → 安装及授权范围内发布 → 留下可恢复、可优化的记录。

流程明确区分作者观点、跨章综合和新增操作；提取不等于读完，示例不等于执行测试，建仓不等于推送成功。源书、全文提取和私有研究笔记放在待发布仓库之外。

## 安装与调用

Codex 安装目录：`~/.codex/skills/book-to-skill`。目录尚不存在时：

```bash
git clone https://github.com/janetariachen-netizen/book-to-skill.git ~/.codex/skills/book-to-skill
```

已有同名技能先检查来源和本地修改，不能覆盖。新技能未出现在当前列表时，在新会话中调用，或明确读取安装目录里的 `SKILL.md`。其他 Agent Skills 环境遵循其实际发现规则。

**新书转换**

```text
请用 $book-to-skill 把我附上的书制作成独立技能。先根据正文判断最有用的用途，通读全书，保留章节出处和适用边界，完成实际测试后安装到本机。先不要上传 GitHub。
```

**继续制作**

```text
请用 $book-to-skill 继续这个书籍转换项目。先核对已有来源指纹、阅读覆盖和产物，只补未完成部分，再完成验证和安装。项目目录：〔目录〕
```

**优化流程**

```text
请用 $book-to-skill 根据下面这次实际失败优化转换流程。先判断是子技能问题还是通用流程问题，做最小修正，执行相关回归任务，并更新版本和优化记录。原请求、输入和实际输出：〔粘贴材料〕
```

若需要 GitHub 发布，在请求中明确说明；技能本身不授予外部上传权限。已授权的常规可逆操作直接完成，不重复索取许可。

## 提取 helper

Python 3.9+ 标准库，无额外依赖：

```bash
python3 scripts/extract_book.py /path/to/book.epub --output /path/to/private/new-run
```

支持 UTF-8 TXT/Markdown、HTML、EPUB 的 OPF spine、DOCX 正文与可用脚注尾注、无加密 PalmDOC/MOBI 压缩 1/2。输出全文、块定位、分块和 manifest；分块可拼回全文。目标必须新建或为空，不覆盖已有提取。块号是本工具的局部定位，不是出版页码。

不执行 OCR、图像理解或语义阅读；PDF、KF8/AZW3/KFX、HUFF/CDIC、非 UTF-8 文本及某些有加密/字体混淆元数据的 EPUB 不受支持，应按协议选择已有的合适工具或说明缺口。表格被摊平，非 spine 材料与有意义的图示须回看。不能绕过 DRM。完整支持范围以 `--help`、实际结果及测试为准。

## 维护与验证

- [阶段流程与字段](references/records.md)：来源、覆盖、规则卡、测试和优化记录。
- [阅读协议](references/reading-protocol.md)：提取核对、全覆盖与恢复。
- [设计方法](references/design-playbook.md)：不同书种和任务如何组织。
- [验证与交付](references/validation-and-release.md)：行为、来源、安装和远端证据。
- [迭代协议](references/iteration.md)及[优化记录](docs/improvements.md)：根据问题做窄修正、复测和回退。
- [回归用例](evals/regression-cases.md)及[本版本验证](evals/results-2026-12-08.md)：区分已执行与待测。
- [来源说明](references/provenance.md)：最初的 Zinsser 长书实践和 GitHub 方法比较。

运行提取工具测试：

```bash
python3 -m unittest discover -s tests -v
```

验证样本覆盖与限制见实际记录；不能把一次长书实践、小册情景或结构校验当作所有书籍都已验证。版本和用例便于继续优化，不会自动修改其他技能、定时运行或上传原始材料。

原创流程、代码和原创测试材料采用 [MIT License](LICENSE)，第三方书籍和材料的权利保持不变。
