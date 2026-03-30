FROM python:3.11-slim

WORKDIR /app

# Minimal dependencies for a sample CBCT preprocessor.
# - SimpleITK: DICOM series -> NIfTI conversion
# - nibabel/numpy: lightweight NIfTI IO + simple math
# - pillow: write a panoramic PNG
RUN pip install --no-cache-dir \
    SimpleITK==2.4.0 \
    nibabel==5.2.0 \
    numpy==2.3.2 \
    pillow==11.3.0

COPY entrypoint.py /app/entrypoint.py

ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "/app/entrypoint.py"]
