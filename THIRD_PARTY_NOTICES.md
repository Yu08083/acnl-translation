# 辞書の出典とライセンス

## JMdict

著作権者は James William Breen と Electronic Dictionary Research and Development Group（EDRDG）です。日本語と英語の JMdict データを使用しています。配信辞書では語義ごとに分割して、見出し、読み、英語の語義、優先度、検索キーを編集用 JSONL と配信用 JSON・バイナリに変換しています。派生データは CC BY-SA 4.0 です。商用利用を含む再配布の条件と定期更新の条件は EDRDG のライセンス声明に従います。 [JMdict プロジェクト](https://www.edrdg.org/dokuwiki/doku.php?id=wiki_index.php_jmdict-edict_dictionary_project) · [EDRDG ライセンス声明](https://www.edrdg.org/edrdg/newlic.html) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

収録版と SHA-256 は `data/sources/catalog.json` に記録しています。公開運用では毎月、`python scripts/import_datasets.py --refresh-jmdict` で配布元の最新版を取得し、差分と検証結果を確認して公開します。

## Animal Crossing: New Leaf Translation Sheet

PanchamBro による翻訳シートを使用しています。シートの「Read Me」は CC BY 4.0 を指定しています。日本語版と北米英語版の名称列から短い名称のみ抽出し、分類、重複の整理、写真名からの人物名抽出を行いました。素材、画像、イベントのセリフは同梱していません。 [翻訳シート](https://docs.google.com/spreadsheets/d/1ENPBD60Qaojcl0yyPSQWHL7vbsI2SqDcPpVrGtQ2xOk/edit) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Nookipedia

写真から得られない住民・NPC名と写真表示上の名前の補正に、Nookipedia のコミュニティ記事を使用しています。再配布する名称データは CC BY-SA 4.0 です。個別記事と編集履歴への参照先は `data/sources/snapshots/acnl-localization-checks.json` に記録しています。 [New Leaf の住民一覧](https://nookipedia.com/wiki/Villager/New_Leaf) · [New Leaf の NPC 一覧](https://nookipedia.com/wiki/Animal_Crossing:_New_Leaf/Characters) · [Nookipedia のライセンス](https://nookipedia.com/wiki/Nookipedia:Development) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

## 配信形式と独自データ

独自の対訳、チャット表現、可変テンプレートの編集データは CC0 1.0 です。個別の編集用レコードにはデータの出典とライセンスを付記しています。JMdict などを再構成した公開用の統合辞書は CC BY-SA 4.0 で配信します。ゲームや作品の名称に関わる商標等は各権利者に帰属します。 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

## Wikidata

Wikidataの構造化データから日本語・英語ラベルと作品間・キャラクター間の関連を取得し、検索用の分類を付けました。構造化データと作品関連の追加パックはCC0 1.0です。取得先、クエリと応答のハッシュ、出力件数は `data/entertainment/sources/wikidata.catalog.json` に記録しています。 [Wikidataのライセンス](https://www.wikidata.org/wiki/Wikidata:Licensing) · [Query Serviceの著作権](https://www.wikidata.org/wiki/Wikidata:SPARQL_query_service/Copyright)

ゲーム、音楽、映画、地名、動植物などの名称も同じ条件の構造化データです。取得記録は `data/domains/sources/wikidata-domains.catalog.json` に記載しています。独自の文法・用法・対訳用例はCC0 1.0です。

## Unicode

C++の正規化テーブルはUnicode Character Database 15.0由来です。ライセンス全文は `documentation/unicode-license.txt` に同梱しています。 [Unicode 15.0](https://www.unicode.org/versions/Unicode15.0.0/)

## 調査したデータ

| データ | 条件と採否 |
| --- | --- |
| EDICT | EDRDG の JMdict と同じ系統。重複収録を避けるため JMdict の英語版を採用。 |
| Wiktionary | 本文は CC BY-SA 4.0 / GFDL。外部引用・素材の条件が項目単位で異なり、既存語義との重複や出典の追跡が必要なため今回は見送り。 [利用条件](https://en.wiktionary.org/wiki/Wiktionary:General_disclaimer) |
| Tatoeba | 通常の文は CC BY 2.0 FR、一部は CC0。個別文への URL 等での帰属表示と翻訳ペアの監査が必要で、一般文も多いため今回は見送り。 [データ配布](https://tatoeba.org/en/downloads) · [利用条件](https://en.wiki.tatoeba.org/articles/show/terms-of-use-v1) |
| ACNL Data Spreadsheet | コミュニティ向け利用案内があるものの、画像や外部データを含む。個別の再配布条件を明示した翻訳シートの名称だけを採用。 [プロジェクトの案内](https://nookipedia.com/wiki/Community:ACNL_Spreadsheet) |
| スラング辞書 | Wiktionary のスラング項目も検討。英語側の自然な受け答えと意味を明示できる独自編集を採用。 |
| AniList | APIの一括取得と永続保管に制約があり、見送り。 [API利用条件](https://docs.anilist.co/guide/terms-of-use) |
| MyAnimeList | データベースの再配信を許可するライセンスを確認できなかったため見送り。 [API仕様](https://myanimelist.net/apiconfig/references/api/v2) |
| Kitsu | API文書のApacheライセンスに加えて配信データの再配布条件を確認する必要があり、見送り。 [API仕様](https://hummingbird-me.github.io/api-docs/) |
| Anime-Planet | 一括取得と配信データの再配布を許可する条件を確認できなかったため見送り。 |
| Anime News Network | 照会頻度と出典表示に条件があり、ファイルによる再配布の許可範囲を確認できなかったため見送り。 [Encyclopedia API](https://www.animenewsnetwork.com/encyclopedia/api.php) |
| Wikipedia | 記事本文に帰属表示と継承条件があるため、Wikidataの構造化データを採用。 [利用規約](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use) |
