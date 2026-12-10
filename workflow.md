# 運用マニュアル

## 1. 作業場所
管理ディレクトリ（main）の親に vendor/、edit/、release/、dist/ を作成します。Worktreeの実体は必要時に自動生成します。他リポジトリと親ディレクトリを共有しないでください。

## 2. 製品登録
powercms.sh import-vendor VERSION SOURCE
バージョンごとに孤立履歴を新規作成します。SOURCEは展開済みの正式製品専用ディレクトリ。他バージョンの履歴・ファイルは引き継ぎません。
シンボリックリンク・特殊ファイル・入れ子Gitは非対応です。製品に秘密情報がないことを確認してください。YAMLを確認しmainへコミットします。
途中で失敗した場合は新規Worktree・ブランチ・台帳を確認し、手動復旧してください。ツールは自動で履歴を消しません。

## 3. 修正・カスタマイズ
powercms.sh create-fix ID BASE [--title TITLE] [--targets VERSION ...] [--depends-on ID ...]
powercms.sh create-custom も同様。BASEは vendor/7.2 等。対象省略時は元バージョンのみ。
例えば CUS-003 を custom/CUS-002 から派生させる場合、CUS-002の確定コミットが台帳に登録済みであること。親依存は自動登録されます。
複数依存の場合はすべての確定元コミットを祖先に含む起点を別途準備してください。release上のcherry-pickコピーは祖先判定を満たさないため、このケースは手動で作業起点を整理します。
ファイルを修正し、git diff で確認して1コミットにまとめ、configのcommitに完全なハッシュを記入。base_commitは自動記録。台帳のIDはfix/customで共通・一意。
開発元が以前の修正済みファイルを基準にしている場合は、その正確な状態から作業してください。

## 4. 横展開
powercms.sh backport ID [VERSION ...]
依存順に対象releaseへ適用し、既適用はスキップ。対象外依存や未確定コミットは拒否。
競合時は当該バージョンを止め、他バージョンは継続します。終了コード1は失敗を含む意味です。
競合解消は該当releaseディレクトリで git status → 編集 → git add → git cherry-pick --continue。
その直後、ツールが出力した PowerCMS-Apply trailer を git commit --amend --no-edit --trailer で記録します。
空コミットは既に実装済みか確認してから git cherry-pick --skip と git commit --allow-empty -m "確認済み: ID" --trailer "PowerCMS-Apply: ID HASH" で記録。
中止は git cherry-pick --abort。解消後はコマンドを再実行してください。
競合なしでも動作確認必須。確認後にのみ配布すること。
取り消しは git revert 対象コミット 後、直後に git commit --amend --no-edit --trailer "PowerCMS-Revert: ID" を付与。
手動移植も確認したコミットに PowerCMS-Apply: ID HASH を付与。通常のrevertだけでは台帳上の取消にならないので必ず記録する。

## 5. 新バージョン
powercms.sh import-vendor 7.3 SOURCE
各案件のtargetsに7.3を追加するか、正式版に取り込まれた場合はintegrated_inに追加します。
powercms.sh build-release 7.3 は対象案件を依存順に適用。既存releaseがあれば未適用だけを追加し、履歴を再構築しません。
supported: false は一括適用対象外。新バージョンの適用判定は手動です。

## 6. 配布
powercms.sh export-patch VERSION [--base COMMIT_OR_TAG] [--output PATH]
既定はvendor→releaseの累積差分。--base は同一バージョンの過去の配布済releaseコミットを指定する差分配布用です。
ZIP内 files/ に配置ファイル、manifest.json に追加・変更・削除、前後SHA256、Gitファイルモード、起点・終点コミットを記録。
削除はmanifestのみ。解凍先を別ディレクトリにして全対象ファイルの事前ハッシュ・対象バージョン・存在有無を検証し、違いがあれば適用を停止してください。
顧客環境のバックアップ・停止手順・権限・実行ビット・削除処理・適用後確認は運用側で実施します。自動インストーラーは付属しません。
配布履歴は git tag -a delivery/7.2/2026-12-10 release/7.2 -m "Approved delivery" のように記録できます（日付は例）。

## 7. 状況・掃除
powercms.sh status: 台帳と明示的な適用/取消trailerに基づく状態。実機への配布済みを示すものではありません。
powercms.sh cleanup fix/FIX-001: 作業ツリーだけ削除。未コミット変更がある場合は拒否。ブランチは残ります。
再展開: git worktree add ../edit/FIX-001 fix/FIX-001
