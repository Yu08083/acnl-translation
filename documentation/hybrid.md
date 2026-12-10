# ハイブリッド翻訳

入力を正規化し、完全一致、型付きテンプレート、共起と語義、活用、対訳用例を使って候補を選びます。Pythonの `HybridDictionary.translate` は `strategy`、`relativeScore`、候補、翻訳済み範囲を返します。`relativeScore` は探索方法に付けた相対値です。`debug=True` で採用したルール、語義の手掛かり、形態素候補を確認できます。

構文翻訳では、動詞と助詞から文の役割を判定し、活用、時刻、数量、否定や疑問を訳文に反映します。「落ちる」は通信、アプリ、試験、物の落下で別の構文を使います。英日では `pick up` や `turn down` の前後から目的語と句動詞を判定します。部分が解決できないときは原文を保持します。

```sh
python -X utf8 clients/python/cli.py --debug --json "明日フレンドに青いバラを3本あげる"
python -X utf8 clients/python/cli.py --profile exact "ミカサが一番好き"
python -X utf8 clients/python/cli.py --profile hybrid "ミカサが一番好き"
python -X utf8 scripts/evaluate.py --split holdout
```

## 配信パック

`manifest.json` の `packDetails` に版、形式、依存関係、ファイル一覧があります。基本バイナリを `packs/base/` で取得できます。分野別バイナリは `packs/gaming/`、`packs/music/`、`packs/geography/` などから取得できます。個別に差分を生成するため、利用するパックだけを更新できます。

活用・文法・用法・対訳用例は `packs/morphology/`、`packs/grammar/`、`packs/usage/`、`packs/translation_memory/` で配信します。構文データは `packs/grammar/composition.json` と `packs/grammar/english-frames.json` です。用法ファイルは言語と見出しで分割します。パック取得例は `python clients/python/update.py CACHE --url https://yu08083.github.io/acnl-translation/api/v1 --pack gaming` です。

## ローカル設定

`LocalPreferences` は独自訳の追加、修正、無効化、インポート、エクスポート、バックアップ、リセットに対応します。`--preferences PATH` でCLIから読み込めます。学習は `enabled_learning=True` を指定し、利用者が実際に選んだ候補を `observe` に渡したときだけ記録します。会話文脈は `Conversations` に会話IDと発言者を渡して使い、初期設定では最大12件、有効期限180秒です。

外部接続の拡張は [プロバイダー仕様](providers.md) に記載しています。既定の動作はローカルです。

## クライアントの範囲

- Pythonは活用、日本語の限定的な語義・構文解析、対訳用例、会話タグ、任意の誤字補正を使います。
- ブラウザーは辞書、テンプレート、短文の構文ルールを双方向で使います。英文の構文翻訳は、ローカルの構文辞書にある語彙を使います。
- C++はバイナリ内の索引と型付きテンプレートを、時間、探索回数、読み込み量を制限して検索します。未解決の英文は、明確に区切られた定型句だけを候補にします。Old 3DSとNew 3DSの実機計測は未実施です。

解析できる構文は配信中の文法ルールと用例から確認できます。文脈が不足した固有名詞、登録されていない構文、曖昧な否定などは原文や候補を返す場合があります。[独立評価の結果](evaluation.md)に、判定の範囲と未対応の文を記載しています。
