# Nguồn của gói theo repo gốc `AgriciDaniel/claude-ads`

Skill trong gói này chép **nguyên văn** từ [AgriciDaniel/claude-ads](https://github.com/AgriciDaniel/claude-ads), nhánh `main`:
không dịch, không rút gọn, không sửa frontmatter.

Mỗi ngày kho so lại với repo gốc (`tools/theo-goc.py`). Repo gốc đổi thì gói lên một bản
vá, Javis báo trong chuông và bạn bấm Cập nhật. Skill bạn đã tự sửa thì Javis giữ lại,
không ghi đè. Commit gốc của bản đang phát hành nằm ở trường `upstream.commit` trong
`index.json`.

Giấy phép gốc: **MIT**, nguyên văn ở `docs/LICENSE-goc*` nếu repo có.

| Skill | Thư mục gốc |
|---|---|
| `paid-ads` | `plugins/paid-ads/skills/ads` |
| `ads-amazon` | `plugins/paid-ads/skills/ads-amazon` |
| `ads-apple` | `plugins/paid-ads/skills/ads-apple` |
| `ads-attribution` | `plugins/paid-ads/skills/ads-attribution` |
| `ads-audit` | `plugins/paid-ads/skills/ads-audit` |
| `ads-budget` | `plugins/paid-ads/skills/ads-budget` |
| `ads-competitor` | `plugins/paid-ads/skills/ads-competitor` |
| `ads-create` | `plugins/paid-ads/skills/ads-create` |
| `ads-creative` | `plugins/paid-ads/skills/ads-creative` |
| `ads-dna` | `plugins/paid-ads/skills/ads-dna` |
| `ads-generate` | `plugins/paid-ads/skills/ads-generate` |
| `ads-google` | `plugins/paid-ads/skills/ads-google` |
| `ads-landing` | `plugins/paid-ads/skills/ads-landing` |
| `ads-launch` | `plugins/paid-ads/skills/ads-launch` |
| `ads-linkedin` | `plugins/paid-ads/skills/ads-linkedin` |
| `ads-math` | `plugins/paid-ads/skills/ads-math` |
| `ads-meta` | `plugins/paid-ads/skills/ads-meta` |
| `ads-microsoft` | `plugins/paid-ads/skills/ads-microsoft` |
| `ads-monitor` | `plugins/paid-ads/skills/ads-monitor` |
| `ads-optimize` | `plugins/paid-ads/skills/ads-optimize` |
| `ads-photoshoot` | `plugins/paid-ads/skills/ads-photoshoot` |
| `ads-pinterest` | `plugins/paid-ads/skills/ads-pinterest` |
| `ads-plan` | `plugins/paid-ads/skills/ads-plan` |
| `ads-reddit` | `plugins/paid-ads/skills/ads-reddit` |
| `ads-report` | `plugins/paid-ads/skills/ads-report` |
| `ads-research` | `plugins/paid-ads/skills/ads-research` |
| `ads-server-side-tracking` | `plugins/paid-ads/skills/ads-server-side-tracking` |
| `ads-setup` | `plugins/paid-ads/skills/ads-setup` |
| `ads-snapchat` | `plugins/paid-ads/skills/ads-snapchat` |
| `ads-test` | `plugins/paid-ads/skills/ads-test` |
| `ads-tiktok` | `plugins/paid-ads/skills/ads-tiktok` |
| `ads-validate` | `plugins/paid-ads/skills/ads-validate` |
| `ads-x` | `plugins/paid-ads/skills/ads-x` |
| `ads-youtube` | `plugins/paid-ads/skills/ads-youtube` |

Tệp dùng chung chép kèm vào skill, đúng chỗ bộ cài chính thức của tác giả đặt:

| Trong gói | Gốc ở repo |
|---|---|
| `skills/paid-ads/scripts` | `plugins/paid-ads/scripts` |
| `skills/paid-ads/claude_ads_core` | `plugins/paid-ads/claude_ads_core` |
| `skills/paid-ads/control-plane` | `plugins/paid-ads/control-plane` |
| `skills/paid-ads/requirements.lock` | `plugins/paid-ads/requirements.lock` |

Chữ duy nhất gói viết lại, trong tệp `.md`. Skill gốc `ads` nằm trong gói với tên thư mục `paid-ads` (javis.marketingskills đã có skill `ads`), nên đường dẫn từ skill con sang nó đổi theo:

| Gốc | Trong gói |
|---|---|
| `../ads/` | `../paid-ads/` |
