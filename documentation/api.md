# API v1

GitHub PagesのプロジェクトURLに `api/v1/` を付けた場所が起点です。JSONはUTF-8です。ブラウザーやクライアントがファイルを取得し、検索と翻訳をローカルで実行します。

| パス | 内容 |
| --- | --- |
| `manifest.json` | 版、対応言語、方向別索引、件数、ファイルのサイズとSHA-256、差分情報 |
| `version.json` | API、辞書、バイナリ形式、最低クライアントのバージョンと更新日時 |
| `stats.json` | 件数と衝突の集計 |
| `ja-en.json`, `en-ja.json` | Gamingモード用の簡易キー・値辞書 |
| `ja-en.bin`, `en-ja.bin` | 3DS向けファイル索引と文字列テーブル |
| `templates.json` | 方向別の型付き可変テンプレート |
| `categories/index.json` | カテゴリ別件数と方向別のページパス |
| `shards/…` | 正規化した検索キーに対応する詳細候補。必要な場合に原文用の分割ファイルも配信 |
| `deltas/index.json` | 公開中の差分パス。初版は比較元がないため空配列 |
| `sources.json` | データソース、版、ハッシュ、ライセンス |
| `categories/{anime,manga,lightnovels,characters,fandom}/index.json` | 作品、キャラクター、ファン用語のカテゴリ索引 |
| `packs/{base,entertainment}/{ja-en,en-ja}.bin` | 基本辞書と作品関連の追加パック |
| `packs/grammar/composition.json`, `packs/grammar/english-frames.json` | 短文の活用、助詞、句動詞を扱う型付き構文データ |

## 詳細検索

`manifest.directions[direction].shards` は分割番号からパスへの対応表です。検索キーのUTF-8バイト列にFNV-1a（初期値 `2166136261`、乗数 `16777619`、32ビット）を適用し、下位8ビットを小文字2桁16進数にします。原文の候補は同じ関数で `rawShards` を検索します。

詳細ファイルは `キー → 候補の配列` です。候補には意味ID、原文、カテゴリ、モード別の訳、代替訳、優先度、検証状態、出典が含まれます。文脈や取り扱い属性がある場合は `context`、`flags` に含まれます。`offensive` は明示指定時に選択でき、`context-required` は関連する文脈が必要です。同じ優先度の候補を文脈で選べない場合、参照クライアントは原文を保持します。

カテゴリの一覧ページは `キー → [表記, Gamingモードの表示例]` です。全候補や出典は詳細検索で取得できます。

正規化はNFKC、ASCII大小文字、アポストロフィ、空白、終端句読点を処理します。日本語の検索キーは標準的なカタカナをひらがなへ寄せます。長音や誤字は独立した別表記として管理します。`ww` から `wwww` と、`wwwww` 以上は別々に扱います。日本語の未登録語中にある部分文字列は置換しません。

## 更新

1. `manifest.json` を再検証するよう要求して取得し、対応バージョンと公開中の辞書版を確認します。
2. 必要なファイルを一時領域に取得し、長さとSHA-256を検証します。以前の版に一致する差分が利用できる場合は、差分適用後のファイルも検証します。
3. 検証したセットを新しいディレクトリに移し、参照先を切り替えます。旧版のディレクトリをロールバック用に残します。

Pythonの更新クライアントは `python clients/python/update.py CACHE --url https://OWNER.github.io/REPO/api/v1` で基本パックを取得します。`--pack entertainment` で追加パック、`--category media.anime` でそのカテゴリのページを取得します。`--profile all` はJSON検索にも使える全ファイルを取得します。`--offline` は現在のディレクトリを表示し、`--rollback` は直前のセットに戻します。

ACDP差分はリトルエンディアンの `magic[4], blockSize:u32, oldSize:u64, newSize:u64, oldSha256[32], newSha256[32]` から始まります。操作は `kind:u8, offsetOrCompressedSize:u32, outputSize:u32` です。種類0は旧ファイルからコピーし、種類1は直後のzlibデータを展開します。出力は最終ブロック以外16,384バイトです。
