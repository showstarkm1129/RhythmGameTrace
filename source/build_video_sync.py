from pathlib import Path
import argparse,json,sys,zipfile
ROOT=Path(__file__).resolve().parent.parent
SOURCE=ROOT/'source';BUILD=ROOT/'build';VIEWER=ROOT/'viewer'
sys.path.insert(0,str(SOURCE))
import touchlog

ap=argparse.ArgumentParser(description='Embed a touch log into source/viewer_template.html -> viewer/* and build/arcaea_touch_video_sync.zip')
ap.add_argument('jsonl',nargs='?',type=Path,default=ROOT/'data'/'touch_compact.jsonl',help='oslog JSONL capture to embed (default: data/touch_compact.jsonl)')
ap.add_argument('--title',default='Cataclysm Cry (INS)',help='display name of the embedded data')
args=ap.parse_args()
log=touchlog.load(args.jsonl)
embedded={'name':args.title,'source':args.jsonl.name,'startedAt':log['zero'].isoformat(),'duration':log['duration'],'strokes':log['strokes'],
          'info':{'records':log['records'],'skipped':log['skipped'],'token':log['token']}}
# '<\/' keeps a name containing "</script>" from closing the script block
html=(SOURCE/'viewer_template.html').read_text('utf-8').replace('__TOUCH_DATA__',json.dumps(embedded,ensure_ascii=False,separators=(',',':')).replace('</','<\\/'))
out=VIEWER/'arcaea_touch_video_sync.html';out.write_text(html,encoding='utf8',newline='\n')
# Local server (viewer + USB recorder) and its capture worker are maintained as real files; copy them byte for byte
for name in ['launch_viewer.py','touch_oslog.py','ai_bridge.py']:
    (VIEWER/name).write_bytes((SOURCE/name).read_bytes())
launcher='''@echo off
setlocal
cd /d "%~dp0"
py launch_viewer.py
if errorlevel 1 (
  echo The py launcher failed. Trying python...
  python launch_viewer.py
)
if errorlevel 1 pause
'''
(VIEWER/'start_viewer.bat').write_text(launcher,encoding='ascii',newline='\n')
# macOS: double-clickable in Finder (needs the executable bit, set below and in the zip)
mac_launcher='''#!/bin/bash
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
"$PY" launch_viewer.py
status=$?
if [ $status -ne 0 ]; then
  echo
  echo "launch_viewer.py failed (exit $status). Press Return to close."
  read -r
fi
'''
(VIEWER/'start_viewer.command').write_text(mac_launcher,encoding='ascii',newline='\n')
(VIEWER/'start_viewer.command').chmod(0o755)
readme='''Arcaea Touch Studio — 使い方

0. 初回だけ: Python 3 と pymobiledevice3 を入れる。
   Windows: py -m pip install pymobiledevice3
   Mac:     python3 -m pip install pymobiledevice3   （Python は python.org か Homebrew で入れる）
1. Windows は start_viewer.bat、Mac は start_viewer.command をダブルクリック（黒い画面は閉じずに置いておく）。
   Mac で初めて開くとき「開発元を確認できません」と出たら、右クリック→「開く」。実行権限が無いと言われたら
   ターミナルで chmod +x start_viewer.command。ターミナルから python3 launch_viewer.py でも同じ。
   画面は左が映像、右が作業ごとのタブ（📥準備 / ⏱同期 / 🖐表示 / 🎵曲 / 🎯判定 / 🤖AI / ⬇書き出し / ？使い方）。
   タブはキー 1〜8 でも切り替えられる。タブの上の「次は: …」を押すと、次にやることのタブが開く。
   ウィンドウが狭いとタブは画面の下に出る。開いているタブをもう一度押すと畳んで映像を大きくできる。

■ iPadのタッチを記録する（USB接続・デベロッパモード有効のiPad）
  a. 右上の「タッチを記録（iPad・USB）」で接続中のiPadが表示されているか確認。
     iPadのロックを解除し、初めてなら「このコンピュータを信頼」を許可する（Macも同じ。iTunes等の追加ソフトは不要）。
  b. 「● 記録開始」を押し、表示が「■ 記録終了」（記録中）に変わるまで待つ（10〜15秒ほど）。
  c. プレイする。終わったら指を離して「■ 記録終了」。数秒後に保存され、自動でビューアに読み込まれる。
  保存先: data/captures/（単体フォルダで使う場合は captures/）。過去の記録はパネルの一覧から開ける。
  記録の名前: 「記録の名前（曲名など）」に入れると touch_日時_名前.jsonl で保存する。記録前・記録中どちらで変えてもよい。
    記録後は一覧の「✎ 名前」か、「0. タッチデータ」の表示名を変えるとファイル名も変わる。
  曲名の読み取り: プレイ画面の右上の曲名欄を文字認識で読み、名前の候補を出す（初回はインターネット接続が必要）。
    「📷 iPadから読む」でiPadの今の画面から。「記録中に自動で読む」がオンなら記録中に自動で。
    ローカル動画を読み込んだときは動画からも読み、「0. タッチデータ」の表示名の下に候補を出す。

■ 動画と重ねる
2. ブラウザが開いたら、譜面動画ファイル（MP4など）を画面にドラッグ＆ドロップするか、「📥 準備」タブの「ローカル動画」で選択。
   YouTubeを使う場合は「YouTube」タブでURLを貼り付けて「読込」。
   別のプレイのタッチログ（.jsonl）も、画面へのドロップか「0. タッチデータ」→「JSONLを開く」で読み込める。
3. 映像のすぐ下の「同期」バーで、動画を最初のノーツを叩く瞬間で止めて「ここが譜面の開始」（最後のノーツで「譜面の終了」も押すとより確実）。
   止めている間は、開始タップの候補が映像の上に番号（★が最有力）で出る。最初のノーツに重なっている番号の候補をクリック。
   「確認再生」で数秒流して確かめる。違えば「次の候補」。
   iPadの画面録画なら、録画時刻から推定したオフセットも出る（「この推定で合わせる」で1秒以内まで合う）。
   候補に本当の開始が無いときは「👆 タッチから開始を決める」（P）。動画もタッチも動かさず、いつも通り再生・シークできる。
   映っているタッチと近くで始まるタッチに緑の輪が出るので、最初のノーツを叩いたタッチの輪をクリックすると、そのタップが譜面の開始に来る。Escでやめる。
4. ±1ms / 10ms / 100ms などで微調整。

■ 曲の設定・曲の遅れ（「3. 曲の設定（BPM・曲の遅れ）」）
  BPMを入れると、譜面の開始を1小節目の頭として、タイムラインに小節と拍の線、「◯小節 ◯拍」、選択タップの判定（何分の線から何ms）が出る。
  曲（音声）の遅れ: ワイヤレスイヤホンで撮影し、ゲーム内オフセットをその遅延に合わせていると、録画の中では曲がノーツより早い。
    撮影環境の遅延: ゲーム内オフセットの値（例 333）。再生と書き出しで曲をこの分遅らせる。
    聞く環境の遅延: 今このPCで使っているイヤホンなどの遅延。その分だけ遅らせる量を減らす（撮影と同じイヤホンなら同じ値）。
    タッチは映像に合わせて同期するので動かさない。ローカル動画のみ。

■ タップの見え方（「タップの見え方（判定・連打の数）」）
  短いタッチは軌跡なし: 指定ms（既定150）未満で離したタップは軌跡を描かず、指の丸と判定だけ出す。
  判定: BPMと小節の頭から引いた線をノーツの時刻として、ずれが判定の幅（既定±25ms）以内なら緑、早ければ赤、遅ければ水色の輪と ±ms を出す。
    ノーツの細かさは「自動」で連打の間隔から選ぶ（1/8〜1/32に固定もできる）。譜面データは無いので、線の間隔の半分より大きいずれは隣の線のずれに見える。
    全体が同じだけずれているときは「平均のずれを 0 にする」。
  連打の数: 続けて叩いたタップをまとまりとして数え、指定の数（既定3）打目から番号を出す。同時押しは1回。
  見た目: 判定の輪の種類（光＋飛び散る線 / 光る二重の輪 / 輪だけ）・大きさ・表示時間、±ms と連打の番号の文字の大きさ・表示時間を変えられる。
    「見本を出す」で見本を流し、「見た目を元に戻す」で既定値に戻る。
  どれも書き出す動画に入る。

■ AIサポート（「AIサポート（配置・連打の判断とアドバイス）」）
  自動では決めにくい「区間ごとの音価（何分の配置か）」と「連打として数えるまとまり」をAIに判断させる。アドバイスや質問もできる。
  「AIの設定」で使うAIを選ぶ:
    Claude Code / Codex: インストール先のフォルダを選ぶだけで実行ファイルを探す（「自動で探す」でいつもの場所から）。ログイン済みのアカウントで動く。
    Anthropic API / OpenAI互換API: APIキー（このPCの ~/.arcaea_touch_studio/ai.json にだけ保存）とモデル。
    LM Studio / Ollama: アプリでローカルサーバーを起動しておく。モデルは「一覧」から選べる。
  「🎼 配置と連打を判断してもらう」→ 提案を見て「この調整を使う」。判定の線と連打の番号が、その区間だけAIの判断に変わる。
  「調整を消して自動に戻す」でいつでも戻せる。調整は同期設定と一緒に保存される。

■ 動画を書き出す（「4. 動画を書き出す」）
  ローカル動画にタッチを重ねたMP4（未対応のブラウザではWebM）を作る。等倍速で再生しながら録画するので、長さと同じだけ時間がかかる。
  書き出し中はこの画面を表示したままにする（隠れているとコマが描かれない）。Escで中止。
  撮影環境の遅延を入れていれば、書き出す動画の曲もその分遅らせるので、イヤホン無しのどの機器でも合う。ファイルはブラウザのダウンロード先に保存される。YouTubeは書き出せない。
5. オフセットや表示調整はブラウザに自動保存され、次に開いたときに復元される。
   ローカル動画だけは自動で開けないので、前回と同じファイルを選び直す。
   別のPCやブラウザに持っていく場合は「設定を保存」でJSONに書き出す。

操作: Space 再生/一時停止、←/→ 100ms移動、Shift+←/→ 約8.33ms移動、[ / ] オフセット±1ms、P タッチから開始を決める、H 操作ヒント、F 全画面、M ミュート。
映像の上の「操作ヒント」で、今使える操作をいつでも確認できる。

YouTubeはネット接続が必要。YouTube側で埋め込み禁止の動画は再生できません。
YouTube APIの制約で、APIキーなしの検索結果をアプリ内に直接表示することはできません。
ローカル動画はファイル選択だけで使用でき、外部アップロードされません。
重要: 動画とタッチログはもともと別の記録なので、曲開始位置を自動判定してはいません。
'''
(VIEWER/'使い方.txt').write_text(readme,encoding='utf-8-sig',newline='\n')
BUILD.mkdir(exist_ok=True)
zipout=BUILD/'arcaea_touch_video_sync.zip'
with zipfile.ZipFile(zipout,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
 for name in ['arcaea_touch_video_sync.html','start_viewer.bat','start_viewer.command','launch_viewer.py','touch_oslog.py','ai_bridge.py','使い方.txt']:
  if name.endswith('.command'):
   info=zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=(0o100755)<<16  # keeps the executable bit when unzipped on Mac
   z.writestr(info,(VIEWER/name).read_bytes(),compresslevel=9)
  else:
   z.write(VIEWER/name,arcname=name)
print({x.name:x.stat().st_size for x in [out,zipout,VIEWER/'start_viewer.bat']})
