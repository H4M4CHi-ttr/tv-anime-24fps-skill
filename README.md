# tv-anime-24fps

ImageGenで原画、作監修正、中割りを描き、24fpsの短いアニメに仕上げるためのCodexスキルです。絵を何枚描くか、どの絵を何コマ見せるかを分けて決めます。線撮りの段階で動きを比べ、彩色後に顔の輪郭や地色、髪の反射を検査します。

[スキル本体](skills/tv-anime-24fps/SKILL.md) ・ [制作工程と出典](skills/tv-anime-24fps/references/sources.md) ・ [振り向きと頷きの検証](reports/turn-nod.md) ・ [固定セルと撮影倍率の比較](reports/fixed-cel.md) ・ [頷きの戻り](reports/nod-return.md)

## 導入

Codexのスキルインストーラーに、次のディレクトリの導入を依頼します。

```text
https://github.com/H4M4CHi-ttr/tv-anime-24fps-skill/tree/main/skills/tv-anime-24fps
```

手動の場合は `skills/tv-anime-24fps` をフォルダーごとプロジェクトの `.agents/skills/` に置きます。配置後のファイルは `.agents/skills/tv-anime-24fps/SKILL.md` です。既存の同名スキルは変更内容を比較してから更新してください。

- 作画にはImageGenが使える環境と、キャラクターの設定画または設定を作るための指示が必要です。独自のサブエージェント設定は不要です。
- 撮影にはPython 3.10以降、FFmpeg（libx264）、ffprobe、ハードリンクを使える作業領域を用意します。地色の処理にはC++17、顔の計測と反射の撮影にはNumPyとSciPyを使います。
- 試写にはMP4を再生できるブラウザーを使います。差分図にはDecompressionStreamが必要です。

## 使い方

たとえば、次のようにカットを指定します。

> $tv-anime-24fps で、横を向いていた人物が名前を呼ばれて振り向き、一度頷く2.5秒のカットを作ってください。最初に線撮りで瞬きの有無を比べてください。髪と肌の地色をCPUで揃え、前髪と奥の目、顎先と首の影を検査してください。

1. [線撮り](skills/tv-anime-24fps/references/line-test.md)で原画と中割りを選び、動きを確かめます。
2. [地色の統一](skills/tv-anime-24fps/references/palette.md)と[撮影](skills/tv-anime-24fps/references/staging.md)を行います。画像のワープや自動補間は使いません。
3. [等速試写](skills/tv-anime-24fps/references/realtime.md)で気になる箇所に印を付け、[隣接差分](skills/tv-anime-24fps/references/frame-differences.md)と[部位別の計測](skills/tv-anime-24fps/references/jaw.md)で原因を探します。
4. [検査票](skills/tv-anime-24fps/references/review.md)に版と所見を記録し、修正後に同じ区間を調べます。

作画済みの短い動画だけを試すこともできます。以下はリポジトリ直下から実行する例です。パスは手元の動画と新しい出力先に置き換えてください。

```sh
python3 -B skills/tv-anime-24fps/scripts/realtime.py /path/to/cut.mp4 /path/to/review.html
```

## 動作確認

```sh
cd skills/tv-anime-24fps
python3 -B -m unittest discover -s scripts -v
```

テストは一時領域に用意した映像信号などで実行します。実際の作画品質や、人が等速で見たときの印象は別に検査します。`assets` のJSONは書式見本です。制作時にはカットごとの原本と台帳を用意してください。

## 公開するものと保管するもの

このリポジトリには再利用できる手順、コード、書式見本、匿名化した検証結果を置きます。制作素材、動画、生成指示、生成履歴、個別の講評、試写記録、保存先の識別情報は非公開の作業場所で管理します。試写用HTMLや差分図には映像や画像が埋め込まれます。

更新時は公開対象のファイルを指定して差分を確認し、テスト後に公開します。非公開の原本、参照先、撮影表、修正前後のデータは版ごとに保管し、別の作業場所で再撮影できるかを確かめます。
