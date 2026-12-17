# 參與貢獻 ReGlyph

[English](CONTRIBUTING.en.md)

ReGlyph 以 AGPL-3.0-or-later 授權發布。設計依據是 [`docs/architecture-plan.md`](docs/architecture-plan.md)；偏離設計的修改請同時更新計畫書，或在 `docs/adr/` 新增 ADR。

## DCO（Developer Certificate of Origin）

本專案**不使用 CLA**，改用 [DCO 1.1](https://developercertificate.org/)。每個 commit 都要加上 sign-off，表示你有權以本專案的授權提交這些修改：

```
Signed-off-by: 你的名字 <you@example.com>
```

用 `git commit -s` 會自動加上。名字與 email 須與 commit 作者一致。

## 提交前

- 執行 `tools/check.sh`。它在本機離線執行檢查，並把結果以 `reglyph/local-check` 回報到 GitHub；`main` 要求這項檢查通過才能合併（見 ADR 0001）。
- 新增第三方相依時，確認授權與 AGPL-3.0 相容，並記入 [`docs/dependencies.md`](docs/dependencies.md)。不得加入 GPL-2.0-only 等不相容的授權，也不得打包作業系統專有字型。
- 介面文字要同時提供 zh-TW、zh-CN、en-US。核心新增會顯示給使用者的英文訊息時，也要在 `ui/src/i18n/core/` 的 zh-TW 與 zh-CN 對照表加上翻譯。
- 不得把繁體中文靜默轉成簡體（或反向）；OpenCC 轉換只能由使用者主動開啟。
- 不得加入任何上傳、遙測或雲端服務相依；所有功能必須離線運作。
