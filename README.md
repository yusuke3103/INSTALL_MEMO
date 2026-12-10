# PowerCMS Git管理ツール

PowerCMSの正式製品、製品バグ修正、共通カスタマイズ、配布用製品を一つの非公開Gitリポジトリで管理します。製品ファイルは同梱していません。

## 必要環境
- Git 2.40以上推奨、Bash、Python 3.9以上、PyYAML 6系
- macOS/Linux想定。Gitのユーザー名・メールアドレス設定済みであること。
- インストール: `python3 -m pip install -r requirements.txt`（必要なら仮想環境を有効化）
- 1作業者ずつ実行してください。並行操作は非対応です。

## 初期化
ZIPを展開し、管理ディレクトリを例えば workspace/main に配置します。
新規リポジトリの場合のみ以下を実行します。

```bash
git init -b main
git add -A
git commit -m "Initialize PowerCMS management"
git config rerere.enabled true
git config rerere.autoupdate false
```

既存リポジトリの場合は、mainにファイルを配置・コミットしてください。
同名ブランチ・既存台帳との衝突は事前に確認してください。

## クイックスタート
```bash
./scripts/powercms.sh import-vendor 7.1 /tmp/PowerCMS-7.1
./scripts/powercms.sh import-vendor 7.2 /tmp/PowerCMS-7.2
./scripts/powercms.sh create-fix FIX-001 vendor/7.2 --targets 7.1 7.2
cd ../edit/FIX-001
# 受領したファイルを対応する相対パスへコピー
git diff
git add -A
git commit -m "fix: FIX-001"
git rev-parse HEAD
cd ../../main
# config/fixes.yml の FIX-001 の commit に上の完全なハッシュを記入
./scripts/powercms.sh backport FIX-001
./scripts/powercms.sh status
# レビュー・テスト後のみ実行
./scripts/powercms.sh export-patch 7.2
./scripts/powercms.sh cleanup fix/FIX-001
git add config
git commit -m "Update patch catalog"
```

各コマンドは --help で引数を確認できます。詳細は docs/workflow.md と docs/branch-rules.md を参照してください。
台帳は空の状態で同梱し、製品登録・案件作成時に自動追加されます。確定コミットは手動記入方式です。

## 検証
`python3 tests/integration.py` は一時ディレクトリに独立したテストリポジトリを作り、実製品を変更せずに検証します。

## 作業ディレクトリ

```text
workspace/
├── main/              # mainブランチ
├── vendor/7.1/        # vendor/7.1（独立履歴）
├── vendor/7.2/        # vendor/7.2（独立履歴）
├── edit/FIX-001/      # fix/FIX-001
├── edit/CUS-002/      # custom/CUS-002
├── release/7.2/       # release/7.2
└── dist/              # 配布ZIP
```

edit はブランチ名ではありません。既存の fix/custom Worktree を移行する場合は、管理ディレクトリから例えば
`mkdir -p ../edit; git worktree move ../fix/FIX-001 ../edit/FIX-001`
を実行してください（既存IDに合わせて変更）。既存vendorの履歴は自動で書き換えません。
新版の導入時は既存の config を上書きしないでください。
