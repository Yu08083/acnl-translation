# C++ クライアント

```sh
cmake -S clients/cpp -B .build/native -DCMAKE_BUILD_TYPE=Release
cmake --build .build/native --config Release
.build/native/acnl-dict docs/api/v1/ja-en.bin --check
.build/native/acnl-dict docs/api/v1/ja-en.bin --stdin gaming
```

Windows のマルチ構成ジェネレーターでは実行ファイルは `Release/acnl-dict.exe` に置かれます。3DS に移植する場合は `-DACNL_BUILD_CLI=OFF` でライブラリだけをビルドできます。必要なのは C++17 と標準 C/C++ ランタイムです。

```cpp
#include "acnl/dictionary.hpp"

acnl::Dictionary dictionary;
acnl::Options options;
options.mode = acnl::Mode::Gaming;
options.max_utf16_units = game_chat_limit;
char result[257];
dictionary.open(path);
dictionary.prime(u8"こん");
const auto status = dictionary.translate(u8"改札あけた", result, sizeof(result), options);
```

`Translated` と `Unchanged` で、出力は終端付きの UTF-8 です。`InvalidText`、`TooLong`、`BufferTooSmall`、`InvalidDictionary` の場合は呼び出し元で原文を維持してください。`utf16_to_utf8` と `utf8_to_utf16` は UTF-16 のサロゲートを検査し、必要なコード単位数を返します。実際のチャット上限は対象版に合わせて設定します。 [ACNL の文字仕様](acnl-chat.md)

`Options::limits` は翻訳 1 回あたりの入力バイト数、処理回数、ファイル読み込み回数・バイト数、経過時間、処理の深さを設定します。`max_depth = 0` では完全一致と正規化検索を行います。`timeout_us` は `0` のとき時刻検査を省略します。`BudgetExceeded` と `Cancelled` は、出力バッファに収まる原文を返します。読み込み中の SD アクセスは完了を待ち、次の操作に進む前に制限を確認します。コールバックは呼び出し中の辞書を操作しないでください。

`Options::context` は `botany` や `multiplayer,chat` といったカンマ区切りのタグを受け取ります。作品 ID が分かっている場合は `Options::series` を設定できます。作品とキャラクターを含むテンプレートでは取得した作品 ID を使って同名キャラクターを絞ります。辞書で確認できないプレイヤー名と村名は `Options::entities` で渡せます。テンプレート内の金額・日付・時刻は登録語に加え、数字、ISO 日付、24 時間表記を認識します。冠詞や複数形は編集済みの候補とテンプレート本文の表現を使用します。

`packs/base` と `packs/entertainment` は別々に開けます。両方がある場合は同じ翻訳方向・バージョンの辞書を `Options::fallback` に渡すと、主辞書に見つからない語とテンプレートを補完できます。統合辞書では両パックの候補を一緒に評価できます。

辞書のオープン、翻訳、ダウンロード、更新処理はゲームとは別のワーカースレッドで実行します。`Dictionary` はスレッドごとに所有してください。ヒープへの辞書の展開は不要です。テンプレートを含む検索と更新には標準ライブラリ用の余裕を含め、ワーカースレッドのスタックを 96 KiB 確保する構成を想定しています。

参照 CLI でダウンロード済み辞書を有効化し、オフラインで呼び出せます。`SIZE` と `SHA256` は manifest の同じ配信ファイルの値です。

```sh
acnl-dict sd-cache/ja-en --install downloaded.bin SIZE SHA256
acnl-dict sd-cache/ja-en --cached 'こん'
acnl-dict sd-cache/ja-en --rollback
```

更新操作はキャッシュのプレフィックスごとに直列化してください。辞書は有効スロットを開いたまま利用でき、成功した更新は、翻訳ジョブの間に新しい辞書を開き直して反映します。`UpdateProgress` が `false` を返すと一時ファイルの書き込みが中止されます。 [バイナリ形式](binary.md)
