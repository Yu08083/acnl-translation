# 外部翻訳プロバイダーの参照インターフェース

Python の `TranslationRouter` は既存の辞書クライアントに重ねて使います。初期設定は `local` です。`MockProvider` はテスト用で、渡された関数をローカルで呼び出します。実サービスとの通信は含まれません。

| モード | 動作 |
| --- | --- |
| Local | 辞書クライアントだけを使用 |
| Hybrid | ローカルの相対スコアが設定値未満のとき、許可に応じてプロバイダーへ渡す |
| Online | 許可に応じてプロバイダーを試行し、失敗時はローカル結果を返す |
| Compare | ローカル結果を表示し、許可がある場合はプロバイダー候補を比較欄に追加 |

```python
from client import Dictionary
from providers import MockProvider, TranslationRouter

dictionary = Dictionary("docs/api/v1")
provider = MockProvider(lambda request: f"Example with {request.text}")
router = TranslationRouter(dictionary, provider)
source = "https://example.org/"

quote = router.estimate(source)
result = router.translate(source, engine="compare", consent=True)
```

`estimate` は通信せずに送信予定文字数、無料枠、課金対象文字数、費用見積もりを返します。`Pricing` の価格・通貨・無料枠は呼び出し元が指定します。保護後の文字数を使用し、送信試行は利用量に加算します。見積もりと総文字数の上限を事前に確認します。

URL、フレンドコード、夢番地、数字、メンション、呼び出し元が指定した名前を番号付きトークンに置き換えます。個別に渡す名前は `protected_terms`、辞書と共有する名前は `named_entities` を使用します。応答のトークンの順序、個数、綴り、間隔を検査し、成功時に元の文字列へ戻します。トークン検証、時間切れ、文字数超過などで処理が成立しない場合はローカルの結果を返します。

キャッシュはメモリ上の SHA-256 キーと保護済みの応答を容量内に保持します。キャッシュに一致した再翻訳では送信しません。`use_cache=False` で再送を選べます。`save_callback` がある場合は `save=True` を指定した回だけ、検証済みの結果をコールバックへ渡します。

プロバイダーの契約は `identifier`、`revision`、`supports(direction)`、`translate(request)` です。`request.text` は保護後の文字列です。`timeout_seconds` は接続処理が時間切れを判断するための設定です。
