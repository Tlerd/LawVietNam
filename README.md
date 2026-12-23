# LawVietNam

Công cụ dòng lệnh tra cứu văn bản pháp luật Việt Nam trên máy của bạn. Văn bản được tách theo từng Điều và lưu trong một file SQLite có tìm kiếm toàn văn.

Đây là công cụ tra cứu, không phải tư vấn pháp lý. Kho dữ liệu có thể thiếu văn bản hoặc sai chữ. Hãy đối chiếu với bản gốc trước khi dùng.

## Cài đặt

Cần Python 3.12 trở lên và khoảng 2 GB trống cho dữ liệu.

```
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
```

Trên Linux và macOS, thay `.venv/Scripts/python.exe` bằng `.venv/bin/python`.

## Lấy dữ liệu

Repo này chỉ có mã nguồn. Tải các file sau và đặt đúng chỗ:

| File | Đặt tại | Nguồn |
|---|---|---|
| `train-00000.parquet`, `train-00001.parquet` | `data/raw/billpham/` | [billpham/vbpl-datapack](https://huggingface.co/datasets/billpham/vbpl-datapack) |
| `metadata.parquet` | `data/raw/th1nhng0/` | [th1nhng0/vietnamese-legal-documents](https://huggingface.co/datasets/th1nhng0/vietnamese-legal-documents) |
| `vie.traineddata` | `data/tessdata/` | [tesseract-ocr/tessdata_best](https://github.com/tesseract-ocr/tessdata_best) |

Mỗi bộ dữ liệu có giấy phép riêng. Hãy đọc giấy phép trước khi dùng lại.

Sau đó tạo kho và lấy văn bản mới từ Công báo và Cổng Chính phủ:

```
.venv/Scripts/python.exe law.py build
.venv/Scripts/python.exe law.py update
```

Lần `update` đầu tiên tải hàng nghìn văn bản nên mất nhiều thời gian. Thêm `--no-ocr` để bỏ qua các bản quét.

## Sử dụng

| Lệnh | Tác dụng |
|---|---|
| `law.py info` | Xem số văn bản và ngày cập nhật cuối |
| `law.py search "vốn điều lệ"` | Tìm Điều luật theo chủ đề |
| `law.py get 122/2025/QH15 14` | Đọc toàn văn một Điều |
| `law.py status 122/2025/QH15` | Xem hiệu lực, bản hợp nhất và văn bản sửa đổi |
| `law.py update` | Thêm văn bản mới |

`--on YYYY-MM-DD` cho biết hiệu lực tại một ngày khác. Chạy `law.py -h` để xem đủ tùy chọn.

`AGENTS.md` là hướng dẫn cho trợ lý AI khi trả lời câu hỏi pháp luật bằng công cụ này.

## Giới hạn

- Kho không có văn bản cấp tỉnh, bản án, án lệ và công văn thuế.
- Trạng thái hiệu lực lấy từ `vbpl.vn` là ảnh chụp ngày 14/10/2026 và đôi khi sai.
- Văn bản có chữ `OCR` được nhận dạng từ bản quét, nên có thể sai chữ hoặc số.
- Tìm kiếm khớp từ, không khớp nghĩa. Hãy dùng thuật ngữ trong luật.

## Kiểm thử

```
.venv/Scripts/python.exe -m pytest -q test_law.py
```
