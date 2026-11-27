# review-with-html 项目规则

通用规则见 `~/.agents/AGENTS.md`。

## 目录与开发预览
- 源码仓：`~/dev/review-with-html/source/`（公开 GitHub 仓 `anewme7/review-with-html` 的唯一源码，保持零第三方依赖与去个人化，绝不写入本机路径、Tailscale 域名或私有项目内容）。
- 核心技能位置：`skills/review-with-html/`（符合 `npx skills add` 发现规范）。
- 正式区：`~/dev/review-with-html/production/`（发版校验与安装验证留档）。
- 开发预览与过程区：`~/dev/review-with-html/work/{preview,evidence,temp,archive}/`（运行 `python3 skills/review-with-html/scripts/render.py examples/sample-proposal.md -o ~/dev/review-with-html/work/preview/demo.html` 生成预览，绝不污染 `source/` 或 `production/`）。

## 验证命令
- 单测：`python3 -m unittest discover -s tests -v`
- 界面改版交付前必须在真实浏览器（如无头 Chrome 截图或本机浏览器）核对中英双语和浅/深色模式。
