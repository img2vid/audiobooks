# Audiobook Studio

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/img2vid/audiobooks/blob/main/audiobook_studio_colab.ipynb)

Turn text, documents, ebooks and scanned images into narrated, word-synced audiobook videos.

## Run in Google Colab

1. Click **Open in Colab**.
2. Optionally choose Runtime → Change runtime type → GPU.
3. Execute the numbered notebook cells in order. Upload a book, review and edit the extracted text, mark chapters, choose voices, upload chapter covers, and render/download the MP4.

The default workflow runs directly inside the notebook, not through an external web server. No Gradio link, tunnel, subscription or password is required for the native interface. Google's free runtime has variable resource and GPU limits; long books may require several sessions. See the [official Colab FAQ](https://research.google.com/colaboratory/faq.html).

OCR and speech recognition use local models after download; dictionary correction is rule-based. Review all corrections. Kokoro is offline after its model is cached; Edge TTS requires internet. Audio-based timestamps are approximate where the recognizer cannot match words.

## Input formats

- Plain text: TXT, Markdown, logs, JSON, subtitles, source files, and other readable text extensions (including extensionless files). Automatic encoding detection supports UTF-8, BOM-marked UTF-16/32 and legacy encodings; Cell 2 offers manual encoding overrides.
- Documents: PDF (including scans), DOCX/DOCM/DOTX/DOTM, RTF, ODT, HTML/XHTML/MHTML, XML and FB2.
- Presentations and spreadsheets: PPTX/PPTM, ODP, XLSX/XLSM, ODS, CSV and TSV (cached spreadsheet values).
- Images: PNG, JPEG, TIFF (including multiple pages), BMP, GIF, WEBP and other Pillow-readable images; local OCR.
- Additional legacy formats: enable **install_extended_converters** in Cell 1 to attempt installation of LibreOffice and Calibre. These support additional formats such as DOC, PPT, XLS, MOBI, AZW3, and other DRM-free ebooks, subject to the converter's actual capabilities. Large converter installations may take additional time.

Cell 2 uses an unrestricted upload picker and identifies several common formats by content. Arbitrary executable, encrypted/DRM-protected, audio/video and proprietary binary formats cannot necessarily be converted to book text. Convert unsupported files to TXT or PDF first. Review imported text before narration.

## Python 3.13 compatibility

The default `auto` engine in Cell 5 prefers Kokoro ONNX 0.6.1, whose published package supports Python 3.13. The model and voice data are downloaded once per model cache; inference is local on CPU. If the neural engine cannot initialize, auto mode chooses another installed local engine or eSpeak NG. eSpeak sounds more robotic. PyTorch Kokoro is optional: enable **install_pytorch_kokoro** in Cell 1 if desired. GPU OCR and Whisper alignment remain available, with CPU fallback. When local speech recognition cannot run, word timing is approximate. Edge TTS is online and must be selected explicitly.

Only use books and images you have permission to publish. Download your results before disconnecting the runtime.
