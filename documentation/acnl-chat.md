# ACNL のチャット文字数と文字コード

作業元に保存された日本版 Welcome amiibo 1.5（タイトル ID `0004000000086200`）の解析とエミュレーター試験では、チャット入力欄の上限は UTF-16 の 32 コード単位でした。ゲームは終端を含む 65 コード単位の領域を送受信時に使用します。漢字などの文字幅と折り返し条件で、入力欄にはこれより短い文字列しか収まらない場合があります。

辞書は UTF-8 です。入力欄へ渡す直前に UTF-16 に変換し、ゲーム側の入力上限をクライアントに設定します。補助平面の文字は 2 コード単位です。変換前後の長さをバイト数と混同しないでください。

日本版 1.5 の確認は作業元の `NativeChatLength.cpp` と `tests/chat_length.py` に記録されています。北米版、欧州版、韓国版の上限と実機上の字幅は未確認です。任天堂の電子説明書はゲーム内チャット機能を案内しています。 [Nintendo 3DS 電子説明書](https://www.nintendo.com/eu/media/downloads/games_8/emanuals/nintendo_3ds_2/animal_crossing_new_leaf_2/ElectronicManual_Nintendo3DS_AnimalCrossingNewLeaf_EN.pdf#page=26)
