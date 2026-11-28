# Project memory

- 2026-11-28: WindowsとMacの両方で使えるようにする方針。移行先のMacは Python 3.15 + pymobiledevice3 11.66.1 が入ることと、`launch_viewer.py` がMacで起動することまで確認。**MacでのiPad実機のタッチ取得は未検証**（iOS 17+ の userspace tunnel がMacで通るか、Windows検証時の 11.36.0 から上がったバージョン差で動くか）。実機がつながったら `python3 -m pymobiledevice3 usbmux list` → ビューアの記録パネルで確認し、結果をここに追記する。
- Mac起動は `viewer/start_viewer.command`（`source/build_video_sync.py` が生成、zipでも実行権限を保つ）。ビルドは `python3 source/build_video_sync.py`。
