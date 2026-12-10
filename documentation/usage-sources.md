# 語義・用法データの出典調査

2026年12月11日時点。用法原本の `data/hybrid/usage.jsonl` は独自編集の CC0 1.0 データです。以下の資料は追加収録の候補として調査しました。

| 資料 | 確認した収録範囲と配布条件 |
| --- | --- |
| UniDic | 国立国語研究所の現代書き言葉版・話し言葉版は GPL v2.0、LGPL v2.1、修正 BSD から選択できます。修正 BSD では商用利用と改変・再配布が可能で、著作権表示・条件・免責条項を保持します。国語研は成果公表時に利用の明記と連絡を案内しています。古文・方言用には CC BY-NC-SA の版があるため、製品名と版ごとに条件を確認します。 [最新版](https://clrd.ninjal.ac.jp/unidic/download.html) · [商用利用](https://clrd.ninjal.ac.jp/unidic/commerce_use.html) · [FAQ](https://clrd.ninjal.ac.jp/unidic/faq.html) |
| 日本語 WordNet | 2.1 は概念、語義、定義、例文を追える WN-LMF パッケージです。2.1 の `wn` パッケージは `omw-en:2.0` を参照します。日本語データの公開ライセンスは、表示と免責条項を保持する条件で用途を問わず複製・改変・再配布を許可します。公開元は版と権利者名を含む表示、公式サイトへのリンク、再配布物へのライセンス同梱を求めています。英語データを同梱する場合はその配布元の条件も適用されます。 [配布元](https://bond-lab.github.io/wnja/jpn/downloads.html) · [日本語データのライセンス](https://bond-lab.github.io/wnja/license.txt) |
| Princeton WordNet | 英語の語義と同義語集合を持つデータベースです。WordNet License は商用を含む用途での利用・複製・改変・再配布を許可します。改変版を含む全コピーに著作権表示・免責条項を保持し、配布の広告に Princeton の名を使用しない条件があります。 [Princeton University の条件](https://wordnet.princeton.edu/license-and-commercial-use) |
| Open English WordNet | 2025 版の追加・改変部分は CC BY 4.0 です。商用利用と改変・再配布が可能で、変更の表示と OEWN チームへの帰属に加え、基礎となった Princeton WordNet への帰属と同梱の `WNDB_License.txt` の条件が適用されます。 [2025 版の配布元](https://en-word.net/downloads) · [ライセンス](https://github.com/globalwordnet/english-wordnet/blob/2025-edition/LICENSE.md) |
| VerbNet | 英語動詞の分類、構文枠、意味役割を収録します。University of Colorado の VerbNet 3.0 License は 3.x にも適用され、商用利用・改変・再配布が可能です。全コピーに著作権表示・免責条項を保持し、利用した応用の説明には配布元指定の文献を引用します。FrameNet 等との対応表は個別に出典を確認します。 [配布元のライセンスと指定文献](https://verbs.colorado.edu/verbnet_downloads/downloads.html) |
| Berkeley FrameNet | 1.7 は英語の意味フレーム、語彙単位、注釈例を含みます。1.7 の NLTK 配布パッケージは CC BY 3.0 Unported と明示しています。商用利用・改変・再配布の際は帰属とライセンスを表示します。配布時は版に付く原本のリリースノートで推奨文献と対象ファイルを照合します。 [FrameNet 公式データ案内](https://berkeleyfn.framenetbr.ufjf.br/framenet_data) · [1.7 の配布メタデータ](https://github.com/nltk/nltk_data/blob/gh-pages/packages/corpora/framenet_v17.xml) |
| Universal Dependencies | 品詞や係り受けの注釈は、ツリーバンクごとに条件が異なります。English EWT は CC BY-SA 4.0 です。Japanese GSD の CC BY-SA 4.0 は注釈が対象で、元の文には別途確認が必要です。Japanese BCCWJ の注釈は CC BY-NC-SA 4.0 で、原文は有償版の利用者向けです。 [UD のライセンス方針](https://universaldependencies.org/contributing/licensing.html) · [English EWT](https://github.com/UniversalDependencies/UD_English-EWT/blob/master/LICENSE.txt) · [Japanese GSD](https://github.com/UniversalDependencies/UD_Japanese-GSD#changelog) · [Japanese BCCWJ](https://github.com/UniversalDependencies/UD_Japanese-BCCWJ/blob/master/LICENSE.txt) |
| Tatoeba | 文の既定ライセンスは CC BY 2.0 FR で、CC0 1.0 の文もあります。再配布時は、CC BY の文に著者とライセンスを表示します。対訳を抽出する場合は両言語の文 ID とライセンスを保持します。音声は投稿者ごとの条件で配布されています。 [ダウンロード](https://tatoeba.org/en/downloads) · [利用規約](https://tatoeba.org/en/terms_of_use) |

追加収録時には、取得元、版、ハッシュ、権利表示、改変内容を記録します。語義の対応、構文枠、係り受け、用例をそれぞれの出典で追跡できる形で取り込み、対訳として公開する語義と用例は別途確認します。
