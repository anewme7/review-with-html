# review-with-html

[English](README.md) · **中文文档**

把 AI 生成的方案、规格文档、Markdown 文稿或双页 HTML 草稿，一键变成**单文件、可离线批注的双页 HTML 评审台**——支持划词评论、删除线、图表/截图右上角「批注这张图」、元素样式点选修改，批完一键复制结构化意见粘回给 AI 改稿。

开箱兼容 **Claude Code**、**Codex**、**Antigravity**、**Kimi Code**、**Cursor** 等支持 Agent Skills（`SKILL.md`）的客户端。

- **零第三方依赖**：只用系统自带 Python 3 标准库，不装 Node 依赖、不装 Playwright、不上传任何内容到云端。
- **单文件完全离线**：原稿里引用的本地图片（`.png` / `.jpg` / `.webp` / `.gif` / `.svg`）会自动以 Base64 内嵌进单个 HTML 文件，发给同事或换电脑双击直接看。
- **界面中英实时切换**：默认按文稿语言自动选择界面语言（支持 `--lang auto|zh|en`），顶部按钮可随时在 **中文 / EN** 间实时切换，连导出给 Agent 的汇总模板也会同步切换。
- **内置浅色 / 深色模式**：顶部一键切换，批注自动保存在浏览器本地存储中。

## 真实界面截图

### 文档页（中文界面）
![中文界面文档页](docs/screenshots/review-zh-light.png)

### 预览页（流程图与「批注这张图」）
![中文界面预览页与流程图批注](docs/screenshots/review-zh-visual.png)

## 一行命令安装

直接安装为全局 Agent Skill：

```sh
npx skills add anewme7/review-with-html
```

如果没有装 Node.js，也可以直接克隆仓库后拷贝 Skill 目录：

```sh
git clone https://github.com/anewme7/review-with-html.git
cp -R review-with-html/skills/review-with-html ~/.agents/skills/review-with-html
```

装完后，直接对你的 AI 助手说人话就行：

> 「先别改代码，把这份方案做成可以逐段批注的 HTML 给我过稿。」

## 10 秒本地试跑

```sh
python3 skills/review-with-html/scripts/render.py \
  examples/sample-proposal.zh-CN.md \
  --project demo \
  --title "周报 CSV 导出改造方案"
```

终端会返回生成好的 `output_path` 和 `open_cmd`。打开后在正文划词即可批注或划删除线，切到顶部「预览页」可对着流程图点「批注这张图」，全部标完点右下角**「一键复制给 Agent」**粘回对话框即可。

修订时编辑同一份源稿，并使用相同的 `--project` 重新渲染：默认只更新当前 HTML，不生成 v2 或带日期的副本。复制意见后，所有批注都继续保留。Agent 改好原稿后，把复制文本里的评审编号和已处理的批注编号交给渲染命令。刷新后只移除这些批注，暂缓、尚未处理和复制后又编辑过的意见继续显示。只有处理不同文档或用户明确要求另建评审时才传 `--new`。

## 双页 Markdown 写法

在普通 Markdown 中间插一行 `<!-- view:visual -->`，脚本会自动拆成左「文档页」和右「预览页」：

```markdown
# 完整方案原文
<!-- summary -->
用几句话总结全文。
<!-- /summary -->
（这里放完整的方案细节，对应左侧「文档页」。）

<!-- view:visual -->

# 方案速览
<!-- summary -->
![全文结构总览图](overview.svg)
<!-- /summary -->
![导出流程示意图](export-flow.svg)

| 待定项 | 方案 A（推荐） | 方案 B |
|---|---|---|
| 导出列范围 | 只导可见列 | 导出全部字段 |
```

同时也支持直接渲染双页 `.html` 原稿（包含 `<article data-view="document">` 与 `<article data-view="visual">` 及内联 `<svg>`），以及纯文本 `.txt`。两页开头用 `<!-- summary -->` 包起来的内容（HTML 原稿用 `<section data-role="summary">`）会显示为「导读 / 总览」。转换或合订已有 Markdown 时加 `--original <原文.md>`，脚本会核对文档页有没有漏掉原文任何一行，漏了会在 `self_check: WARN` 里列出来。页面里鼠标悬浮批注即可看到批注内容，点一下会定位到右侧批注列表。

### 用几行文字画总览

先从原文提炼阶段、并列支柱和它们之间的关系，再把下面的块独立放进预览页。脚本会画成支持批注和深色模式的离线矢量图。空间线框、复杂互动网仍可直接用手写 SVG。

```diagram
flow 发布 | 试用就绪
- *试用 | 请五位读者试读
- 上线 | 分批开放 | 跟踪留存
link 2 | 上线前验收下列两项
grid 验收项 | 发布前
- 易用性 | 能独立完成
- 可靠性 | 断网可恢复
caption 从试用走到上线
```

组名后的 `|` 可写右上角状态。每个 `-` 加一张卡片，用 `|` 分隔各行副标题。流程后可写 `link`，从第几张卡片（从 1 数起）连到下一组。末行可写图注。双页 HTML 在预览页用 `<pre data-diagram>…</pre>` 包同样的文字，正文里的 HTML 特殊字符按 HTML 规则转义。卡片标题前加 `*` 标出当前步骤或关键决定（最多 2 张）。超过 9 张卡片时会提示拆成一张总览加一张细节图。写错时会保留描述并给出 WARN。`mermaid` 块无法离线画出，自检会提示改写。

渲染结果里的 `diagrams` 会列出自动画了几张、手写 SVG 各叫什么。手写 SVG 请把 `<title>` 放在第一个子元素（或配 `<figcaption>`），批注时才知道指的是哪张图；没有名字会给出 WARN。同一种形状反复手写，就该考虑加成新的写法。

## 自定义目录与可选远程 / 尾网预览

默认输出目录为 `~/review-with-html/<项目名>/`（不污染你的代码仓库），不会自动启动后台服务。配置预览端口后，持续运行的服务只绑定 `127.0.0.1`，且只提供生成的评审 HTML，不开放源稿、状态文件或目录列表；是否允许尾网设备访问由 Tailscale Serve 等私有反代单独控制。常用配置命令：

```sh
# 查看当前输出目录与预览配置
python3 skills/review-with-html/scripts/render.py --show-config --project my-app

# 更换总输出目录
python3 skills/review-with-html/scripts/render.py --set-output-dir ~/Documents/reviews

# 可选：配合 Tailscale Serve 等私有反代开启跨设备 HTTPS 预览
python3 skills/review-with-html/scripts/render.py \
  --set-preview-url https://your-host.ts.net/reviews \
  --set-preview-port 50289

# 查看后台预览服务是否正在运行
python3 skills/review-with-html/scripts/render.py --show-config

# 停止后台服务，但保留预览设置
python3 skills/review-with-html/scripts/render.py --stop-preview

# 停止后台服务并禁用预览
python3 skills/review-with-html/scripts/render.py --clear-preview

# 恢复全部默认配置
python3 skills/review-with-html/scripts/render.py --reset-config
```

## 运行测试

```sh
python3 -m unittest discover -s tests -v
```

## 开源协议

[MIT](LICENSE)
