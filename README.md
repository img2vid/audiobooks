# Audiobook Studio

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/img2vid/audiobooks/blob/main/audiobook_studio_colab.ipynb)

Turn text, documents, ebooks and scanned images into narrated, word-synced audiobook videos.

## Run in Google Colab

1. Click **Open in Colab**.
2. Optionally choose Runtime → Change runtime type → GPU.
3. Execute the numbered notebook cells in order. Upload a book, review and edit the extracted text, mark chapters, choose voices, upload chapter covers, and render/download the MP4.

The default workflow runs directly inside the notebook, not through an external web server. No Gradio link, tunnel, subscription or password is required for the native interface. Google's free runtime has variable resource and GPU limits; long books may require several sessions. See the [official Colab FAQ](https://research.google.com/colaboratory/faq.html).

OCR and speech recognition use local models after download; dictionary correction is rule-based. Review all corrections. Narration and alignment run on the Colab machine after model downloads. Audio-based timestamps are approximate where the recognizer cannot match words.

## Input formats

- Plain text: TXT, Markdown, logs, JSON, subtitles, source files, and other readable text extensions (including extensionless files). Automatic encoding detection supports UTF-8, BOM-marked UTF-16/32 and legacy encodings; Cell 2 offers manual encoding overrides.
- Documents: PDF (including scans), DOCX/DOCM/DOTX/DOTM, RTF, ODT, HTML/XHTML/MHTML, XML and FB2.
- Presentations and spreadsheets: PPTX/PPTM, ODP, XLSX/XLSM, ODS, CSV and TSV (cached spreadsheet values).
- Images: PNG, JPEG, TIFF (including multiple pages), BMP, GIF, WEBP and other Pillow-readable images; local OCR.
- Additional legacy formats: enable **install_extended_converters** in Cell 1 to attempt installation of LibreOffice and Calibre. These support additional formats such as DOC, PPT, XLS, MOBI, AZW3, and other DRM-free ebooks, subject to the converter's actual capabilities. Large converter installations may take additional time.

Cell 1 opens an unrestricted upload picker after installation by default. Cell 2 automatically imports that book, or offers its own picker if no book was staged. To bypass a broken browser upload widget, upload the document through Colab's Files sidebar, copy its path, and enter it in Cell 2's `manual_file_path`. Disable `upload_book_after_install` in Cell 1 to skip its picker; disable `use_book_uploaded_in_cell_1` in Cell 2 to choose another book. Cell 2 identifies several common formats by content. Arbitrary executable, encrypted/DRM-protected, audio/video and proprietary binary formats cannot necessarily be converted to book text. Convert unsupported files to TXT or PDF first. Review imported text before narration.

## Local-only speech and alignment

Cell 5 offers **auto**, **kokoro_onnx**, and **espeak**. All speech synthesis runs on the allocated Google Colab virtual machine, not a remote inference API. The Kokoro ONNX model and voices are fetched as static files from GitHub releases. The optional open-source Whisper alignment engine uses its official static model download server, not Hugging Face. Neither model download sends your book text or audio. Whisper runs on the Colab GPU when available; Kokoro ONNX and eSpeak run on CPU.

There is no Edge TTS, hosted Hugging Face inference, Hugging Face model download, or PyTorch Kokoro in the application workflow. If neural synthesis cannot initialize, auto selects local eSpeak NG (more robotic). If alignment cannot initialize, approximate timing is used. Internet is needed initially for software and model downloads, not for speech synthesis.

Only use books and images you have permission to publish. Download your results before disconnecting the runtime.
