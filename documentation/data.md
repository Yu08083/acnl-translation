# データ管理

原本は `data/` 以下のJSONLです。JMdictはエントリー番号と既存語義を照合し、更新時も一致する語義のIDを維持します。オリジナルのチャット辞書は挨拶、リアクション、取引、ゲーム向け会話などに分割しています。

語義1件は意味ID1件です。検索キーは各言語内の正規化済みキーを重複排除して計上します。別表記はエントリーと言語ごとに既定表記以外の正規化済みキーを数えます。候補数は語義と言語ごとの異なる訳文の数です。テンプレートのスロットに単語を適用して得られる文は件数に含めません。検証済み件数は編集用原本の `verified` を用います。

## 定期収集と編集

Actionsの **Refresh source snapshots** は月次と手動実行に対応し、JMdictとWikidataを更新します。元データの版とハッシュ、追加・更新・削除したIDの件数を `data/sources/history/` に記録します。検証を通過した更新はプルリクエストで確認でき、`main` への取り込みが配信を開始します。GitHubのリポジトリ設定でActionsによるプルリクエスト作成を有効にします。

`python scripts/import_wikidata_media.py --snapshot YYYY-MM-DD` はデータ取得済みのクエリをSHA-256付きのチェックポイントから再開します。`--offline` はそのスナップショットを再利用します。WikidataのIDと収録媒体で重複を確認し、関連作品のIDを保持します。同じ表記の異作品は文脈で扱います。Wikidataの名称は `nameStatus` と `verified` で編集済みの公称・通称と区別しています。

手動編集は `data/entertainment/` の `original.jsonl` に追加します。ソースの再取得時はインポートファイルを更新します。データソースと再配布条件は [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) にあります。

## 新規言語

既存の意味IDの `languages` に言語コードと表記を追加し、`dictionary.json` の `directions` に検索方向を登録します。地域コードは `zh_hans` の形式です。言語固有の正規化、候補優先度、テンプレートは言語担当者が検証します。
