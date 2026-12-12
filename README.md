# 行业早报

每天一页 A 股、黄金、财经与 AI 动态。北京时间周一追加卫星通信科研周报。网页可以按板块筛选，也可以从页首切换历史日期。归档保留最新一期起算的 30 个自然日。

## 1. Windows 本地验收

在 PowerShell 中进入本目录。项目使用 Python 3.12 标准库和 Node.js 24 自带的测试运行器，无需安装 Python 或 npm 依赖。

```powershell
Set-Location -LiteralPath 'D:\synching_study\bupt api\industry-brief'
python -m venv --without-pip .venv
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/middleware.test.js
```

离线测试使用本地 fixture，覆盖接口解析、行情和订阅源降级、主模型超时切备选、编造链接拦截、北京时间周一、30 天归档、HTML 转义、纯阅读控件和签名 Cookie。

## 2. 本地真实试跑

在本目录创建被 Git 忽略的 `.env.local`，写一行 `ZHIPU_API_KEY=你的密钥`。也可以由运行环境提供 `ZHIPU_API_KEY`，环境变量优先。终端会逐源报告成功、有效候选数、限流、超时、访问受限或数据校验失败。

```powershell
.\.venv\Scripts\python.exe -m brief
.\.venv\Scripts\python.exe -m brief --include-weekly
```

双击 `dist/index.html` 查看普通产物，双击 `dist/weekly-preview/index.html` 查看强制附加周报的独立预览。直接打开静态文件无需 Cloudflare 账户。要测试按历史日期生成，可追加 `--date YYYY-MM-DD`。回填使用当前公开接口仍提供的数据，并按指定日期过滤。RSS 滚动窗口、论文索引覆盖和行情可用日期都会影响结果。

## 3. 来源、日期与缺失处理

| 板块 | 来源 | 日期和兜底 |
| --- | --- | --- |
| A 股 | 东方财富日线、腾讯行情收盘快照 | 显示来源给出的最近可取、早于早报日的收盘点位及涨跌幅，标明交易日期，最长回看 8 天。腾讯快照须通过收盘时间校验。 |
| 黄金 | Gold API 现货、Yahoo Finance COMEX 期货 | 分别显示北京时间报价日期或交易所日期及美元/金衡盎司。参考人民币价用同日 Frankfurter 或 Yahoo Finance 的 USD/CNY 乘以美元报价，再除以 31.1034768。没有同日汇率时保留美元报价。 |
| 财经、AI | CNBC Finance、BBC Business、界面新闻、Hugging Face Blog、Hacker News、GitHub Blog | 从固定订阅源取标题、链接和摘录，每个来源独立降级。 |
| 科研、产业 | OpenAlex、IEEE TOC、arXiv；3G4G Blog、SpaceNews、SatNews | OpenAlex 免 Key 查询正式期刊和会议，优先 IEEE 候选。IEEE TOC 和 arXiv 分别补充正式论文和预印本，论文保留期刊或发布来源。 |

行情请求依次发出，单接口超时设为 12 秒。无有效行情时对应卡片显示“今日行情数字暂未取到”及原因。行情数字由代码直接渲染，参考金价的汇率换算也在代码内完成。

智谱文本模型只接收资讯候选。主节点 `glm-4-flash-250414`，备选 `glm-4.7-flash` 关闭 thinking。单次请求超时 60 秒，瞬时错误重试一次。条目必须通过 `source_id` 和原始链接的精确匹配，页面使用采集记录内的标题、出处与链接。中文提炼不可用时，显示来源原文摘录。候选不足时按实际条数展示。

## 4. 由你上线到独立 Cloudflare Pages

### GitHub

1. 在 GitHub 新建 **Private** 仓库，仓库文件直接来自本目录。打开仓库根目录时应能看见 `brief/`、`functions/` 和 `.github/workflows/`。提交前核对待提交清单，确认 `.env.local`、`.cache/`、`.venv/` 和 `dist/` 均已排除。
2. 在仓库的 **Settings → Secrets and variables → Actions → Secrets** 新建 `ZHIPU_API_KEY`。
3. 如需先看 GitHub Runner 的数据源证据，进入 **Actions → 行业早报 → Run workflow** 手动运行。日志列出每个实际尝试的来源，`industry-brief-site` artifact 提供静态预览。暂未设置 Pages 项目变量时，工作流仅构建并保存产物。

### Cloudflare Pages

1. 在 **Workers & Pages** 新建独立 Pages 项目。要绑定私有仓库，选择 **Connect to Git → GitHub**，授权该新仓库并选中其默认分支，输出目录为 `dist`。创建后，在项目的 **Build → Branch control** 关闭生产和预览分支自动构建。Git 绑定的首次默认构建可能因没有提交 `dist/` 而失败，第一次有效构建在 GitHub Actions 中完成。也可以使用独立的 **Direct Upload** Pages 项目并由同一个工作流发布。 [Cloudflare Git integration](https://developers.cloudflare.com/pages/get-started/git-integration/) · [Direct Upload 与 CI](https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/)
2. 在 Pages 项目 **Settings → Variables and Secrets** 的 Production 设置 `SITE_PASSWORD` 与独立的随机 `COOKIE_SECRET`。如使用 Preview，也在对应环境填写。在 **Settings → Runtime → Fail open / closed** 选择 **Fail closed**，以便 Functions 达到免费额度时继续保护归档。口令有效会话为 7 天，修改任一值会使旧会话失效。 [Pages Functions 路由与限额行为](https://developers.cloudflare.com/pages/functions/routing/)
3. 在 Cloudflare 创建只针对目标账户的 **Account → Cloudflare Pages → Edit** API token，记录该账户的 Account ID。
4. 回到 GitHub 的 **Settings → Secrets and variables → Actions → Secrets**，新建 `CF_API_TOKEN` 与 `CF_ACCOUNT_ID`。在 **Variables** 新建 `CF_PAGES_PROJECT`，值填独立的 Pages 项目名。这一步启用工作流中的部署步骤。核对 Pages 的生产分支与 GitHub 默认分支一致。
5. 手动跑一次工作流。访问新的 Pages 地址，验证匿名打开主页、归档和静态资源会进入登录路径，正确口令能进入页面，错误口令被拒。把这个 HTTPS 地址存入浏览器书签。
6. 工作流以后按 UTC `0 0 * * *` 调度，即北京时间 08:00。GitHub 的整点工作流可能排队。每次构建会从上一份 GitHub artifact 恢复归档再生成新版；自动运行必须在默认分支上。 [GitHub Actions 调度排查](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows)

若本机或 Actions 环境的行情源连续不可用，先保留日志中的供应商名称和受控错误类别，再据此评估替代公开行情源。源码、缓存、虚拟环境分别位于本目录。若使用 Syncthing，可自行忽略该目录下的 `.env*`、`.venv`、`.cache` 和 `dist`。
