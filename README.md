# ACNL Translation API

『とびだせ どうぶつの森』の日英チャットに使う辞書です。略語、定型文、北米版のゲーム内名称、一般語彙を収録しています。ブラウザー、Python、C++で検索でき、配布後はローカルで利用できます。

[ブラウザーで使う](https://yu08083.github.io/acnl-translation/) · [API](https://yu08083.github.io/acnl-translation/api.html) · [収録件数](https://yu08083.github.io/acnl-translation/api/v1/stats.json)

## ビルドと確認

Python 3.12、Node.js 22以上、C++17コンパイラを使用します。

```sh
python scripts/validate.py
python scripts/build.py
python scripts/validate.py --release docs/api/v1
python -m unittest discover -s tests
node --test tests/*.test.mjs
python scripts/evaluate.py --split holdout
python -m http.server 8000 --directory docs
```

ブラウザーで `http://localhost:8000` を開きます。Pythonの例は `python -X utf8 clients/python/cli.py --direction ja-en --mode gaming "改札あけた"` です。標準入力を渡すと1行ずつ翻訳します。

`cmake -S clients/cpp -B .build/cpp` と `cmake --build .build/cpp --config Release` でネイティブ参照クライアントをビルドできます。[API仕様](documentation/api.md)、[バイナリ仕様](documentation/binary.md)、[C++の使い方](documentation/cpp.md)に統合方法を記載しています。

## GitHub Pages

公開リポジトリのルートにこのディレクトリの内容を配置し、**Settings → Pages → Source** で **GitHub Actions** を選びます。`main` にプッシュするか **Deploy dictionary to Pages** を手動実行すると、検証済みの `docs/` が公開されます。

辞書内容を更新するときは `dictionary.json` のバージョンと更新日時を進めます。公開中の直前版と比較し、小さく配布できる差分を自動生成します。同じバージョンの内容を変更すると検証が止まります。

## データ

`data/` のJSONLが編集用データです。アニメ・漫画・ライトノベルは `data/entertainment/` で管理します。ソース情報と再配布条件は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を参照してください。JMdictとWikidataの月次更新と手動修正の手順は [データ管理](documentation/data.md) に記載しています。

辞書にない文章や意味を絞れない表現は原文が残ることがあります。一般語彙とWikidataから取得した名称には未検証データが含まれます。3DSの文字予算は組み込み先から指定できます。PCでの測定結果は[ベンチマーク](documentation/native-benchmark.md)に記録しています。

[ハイブリッド翻訳](documentation/hybrid.md)に文法、用法、ユーザー辞書と各クライアントの対応範囲を記載しています。
