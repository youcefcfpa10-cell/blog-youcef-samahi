import os
import sys
from pathlib import Path

try:
    import cloudinary
    import cloudinary.uploader
except ImportError:
    sys.exit("ثبّت المتطلبات أولاً: pip install -r requirements.txt")


def main():
    cloudinary_url = os.environ.get("CLOUDINARY_URL", "").strip()

    if not cloudinary_url:
        sys.exit("اضبط CLOUDINARY_URL في ملف .env المحلي أو في بيئة الطرفية.")

    if len(sys.argv) != 2:
        sys.exit("الاستخدام: python upload_cv_original.py path/to/cv.pdf")

    pdf_path = Path(sys.argv[1]).expanduser().resolve()

    if not pdf_path.is_file():
        sys.exit("ملف PDF غير موجود.")

    if pdf_path.suffix.lower() != ".pdf":
        sys.exit("الملف يجب أن يكون PDF.")

    if pdf_path.stat().st_size > 25 * 1024 * 1024:
        sys.exit("حجم الملف يتجاوز 25 ميغابايت.")

    cloudinary.config(cloudinary_url=cloudinary_url)
    folder = os.environ.get("CLOUDINARY_FOLDER", "samahi-blog")
    public_id = f"{folder}/cv-original"

    result = cloudinary.uploader.upload(
        str(pdf_path),
        resource_type="raw",
        type="authenticated",
        public_id=public_id,
        overwrite=True,
        invalidate=True
    )

    print("تم رفع ملف السيرة الذاتية بأمان إلى Cloudinary.")
    print("أضف هذا المتغير في Render:")
    print(f"CV_ORIGINAL_PUBLIC_ID={result['public_id']}")


if __name__ == "__main__":
    main()