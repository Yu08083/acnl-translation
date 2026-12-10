# 作品・人物データの取得

Wikidataの日本語・英語ラベルを、作品や登場人物の項目IDで結び付けます。作品はアニメ、漫画、ライトノベル、特撮に分けます。登場人物はアニメ・漫画の登場人物として分類された項目を取得し、登場作品との関連を別クエリで取得します。映画、短編、テレビシリーズ、OVA、ONAなどはWikidataの分類から判別します。公開年には初出日の候補から最も早い年を使います。

Wikidataの構造化データはCC0 1.0です。取り込み行には出典項目のURLと `nameStatus: community_label` を記録します。英語ラベルにはローマ字題やコミュニティで使われる題名も含まれるため、レーベルや版元の正式英語名としての検証状態は `verified: false` です。編集データの公式表記には確認先を付けます。

[Wikidataの利用条件](https://www.wikidata.org/wiki/Wikidata:Copyright)・[Wikidata Query Service](https://www.wikidata.org/wiki/Wikidata:SPARQL_query_service/API)

## 取り込み

```sh
python scripts/import_wikidata_media.py --snapshot 2026-12-11
python scripts/import_wikidata_media.py --snapshot 2026-12-11 --offline
```

取得済みの応答とチェックポイントは `data/external/wikidata-media/<日付>/` に保存します。クエリと応答のSHA-256が一致したカテゴリを再利用します。`--offline` は保存済みの応答から編集用の圧縮JSONLを再生成します。最初の形式・年付与前のスナップショットを再現する場合は `--without-work-metadata` を付けます。

インポーターが更新するファイルは `wikidata.jsonl.gz` と `data/entertainment/sources/wikidata.catalog.json` です。手編集の `original.jsonl` と用語ファイルはそのまま使えます。ソースカタログから取得元、クエリ、取得日時、応答と出力のハッシュ、カテゴリごとの件数を確認できます。

Wikidataの1項目に1つの安定IDを使います。同じ媒体で手編集データと両言語の表記が一致する作品は、取得した公開年・形式が一致する範囲で統合します。公開年または形式の相違を確認できる場合は、別の出版・公開単位として保持します。書誌上の曖昧さ回避だけに使われる括弧付きラベルは取り込み対象から外します。
