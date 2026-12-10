# 分野別の名称辞書

ゲーム、映画・テレビ、音楽、地理、スポーツ、ブランド、料理、動植物、公開人物の名称をWikidataの日本語・英語ラベルから収録します。動植物には種の分類と、両言語で登録された一般名を使います。人物と一部の作品は日本語版Wikipediaの記事への関連がある項目を対象とします。

Wikidataの構造化データはCC0 1.0で提供されます。出典は各項目のWikidata IDで確認できます。コミュニティのラベルと一般名は個別検証前の状態を保持します。[Wikidataの構造化データの利用条件](https://www.wikidata.org/wiki/Wikidata:Copyright)

```sh
python scripts/import_wikidata_domains.py --snapshot 2026-12-11
python scripts/import_wikidata_domains.py --snapshot 2026-12-11 --offline
```

取得した生データは `data/external/wikidata-domains/<日付>/` に保存します。対象クエリと応答データのSHA-256が一致したグループは取得を再開するときに再利用します。編集用出力は `data/domains/` 内の `*.wikidata-domains.jsonl.gz` です。`data/domains/sources/wikidata-domains.catalog.json` で対象日、グループ別のクエリ、取得日時、応答と出力のハッシュを参照できます。

`--group brands` のように対象グループを指定できます。その他のグループは前回のファイルと出典を引き継ぎます。
