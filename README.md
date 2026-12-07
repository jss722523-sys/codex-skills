# Codex Skills（公开合集）

TikTok Shop 运营与商品上架相关的 Codex 技能合集。每个技能是独立目录，可单独复制安装，互不依赖。

> **使用声明**：本仓库内容仅限个人学习与自用，**禁止转售、二次分发与商业使用**。fork、下载 ZIP 或转载到其他平台同样受此限制。完整条款见 [LICENSE](LICENSE)。

## 技能清单

| 技能 | 用途 | 目录 |
| --- | --- | --- |
| **货叮咚采集箱链接优化** | 把 1688 采集来的商品改造成可直接上架的状态：回源核价、SKU 级重量体积、标题重写、中译英文案、图片本地化与删除非产品图。字段轮 + 图片轮，两份证据读回通过才打红旗。 | [`skills/huodingdong-collection-link-optimization/`](skills/huodingdong-collection-link-optimization/) |
| **TikTok Shop 店铺数据分析** | 店铺经营分析的判定规则与口径：先锁口径再做漏斗诊断、商品卡五池分层与广告去留、GMV Max 诊断、素材与商品页分析、政策核验与固定输出规范。 | [`skills/tk-store-operations-skill/`](skills/tk-store-operations-skill/) |
| **FastMoss 选品 × 1688 货源匹配** | 用 FastMoss 榜单做 TikTok Shop 选品并匹配 1688 货源：默认准入指标、赠品/占位链接排除、A–D 证据分级、1688 七维 100 分同款评分（权重 25/25/15/10/10/10/5，等级 A/A-/B+/B/B-）、榜单分层与 27 列合并表输出规范。 | [`skills/fastmoss-product-selection/`](skills/fastmoss-product-selection/) |

每个目录内的 `README.md` 是该技能的详细介绍，`SKILL.md` 是正文。

## 安装

把需要的技能目录整个复制到 Codex 技能目录：

```text
# Windows
%USERPROFILE%\.codex\skills\

# macOS / Linux
~/.codex/skills/
```

例如 `skills/huodingdong-collection-link-optimization/` 整个拷进去，重启会话后按技能名调用。技能之间独立，只装一个也可以。

## 共同边界

- **只做分析与草拟。** 改预算、建/停计划、改价、发布商品或内容、联系达人、发券、库存与物流设置等账户写入，都必须先展示拟执行内容并取得明确确认。
- **不套用别人的数字。** 阈值与参数只来自本店历史、财务、库存资料或用户确认。
- **政策实时核验。** 费率、税务、履约、资格、类目与广告规则按站点和日期变化，结论前查官方来源；第三方工具与课程只作线索。
- **不含账号数据。** 仓库里没有任何店铺数据、账号凭据、供应商信息或真实商品记录，使用时需要你自己登录对应平台。

## 说明

- 公开仓库只保留脱敏后的规则与脚本；内部完整版（含实测证据、历史归档）不在此仓库。
- 各技能的内容如有出入，以内部规则库为准，再回流到这里。
- 版本：2026-12-07 首次汇总发布；2026-12-07 新增 FastMoss 选品 × 1688 货源匹配技能。
