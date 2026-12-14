# Model YuNet

`face_detection_yunet_2023mar.onnx` dipakai `highlights.py` untuk deteksi
facecam. Ini model opsional: kalau `opencv-python-headless` tidak terpasang
atau model tidak ada, pipeline otomatis fallback ke heuristik warna kulit.

| File | Sumber | Lisensi |
|---|---|---|
| `face_detection_yunet_2023mar.onnx` | [OpenCV Zoo — face_detection_yunet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) | MIT (`LICENSE-YuNet.txt`) |

- Ukuran: ±228 KB
- SHA-256: `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`
- Model mendeteksi wajah sekitar 10–300 px. Pipeline menyampel 640 px, 2 fps,
  lalu memperluas box wajah menjadi panel facecam.
- Paket OpenCV yang dipakai: `opencv-python-headless<5` (model `2023mar`
  memakai input shape tetap; OpenCV 5 butuh model dynamic `2026may`).
- Override lokasi model dengan env `CLIP_STUDIO_YUNET_MODEL`.

Install opsional:

```bash
uv pip install --python .venv/bin/python "opencv-python-headless<5"
```

Pakai:

```bash
.venv/bin/python highlights.py video.mp4 --facecam-detect yunet --no-facecam-preset
```
