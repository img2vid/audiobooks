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


## Advanced production studio

The original local narration and OCR workflow remains available. Existing WAV files and word timings can be reused; the new render signature automatically rebuilds videos made with the old layout.

- **Cell 7 — Cover artwork:** Upload one cover, apply it to multiple chapters, bulk upload numbered images (for example `chapter_0001.png`), select a file already in Colab, generate chapter title cards with book/author and custom colors, or keep existing artwork. Turn off `only_missing_covers` to replace saved covers.
- **Cell 8 — Video:** Choose 480p/720p/1080p landscape, 720p/1080p portrait, or 1080p square; 24/25/30/60 FPS; H.264 quality/preset; chapter number, range, or all chapters. Preview up to 60 seconds without overwriting full chapter videos. Render individual chapters or join them.
- **Reading experience:** Single-word focal-letter highlighting, plain words, short phrases, active-word karaoke phrases, or cover-only mode. Customize the font, size, bold, text/accent/panel colors, opaque panel width/height/position and padding. Extremely long text may be horizontally compressed. Timing remains approximate where the local recognizer cannot match words.
- **Artwork and branding:** Fit, fill, blurred fit or solid narration background; optional dimming, blur, chapter title, watermark, progress bar and configurable chapter intro/outro.
- **Audio mastering:** Optional high-pass filter, dynamic level normalization, gain and peak limiting; loop a user-supplied background track with adjustable volume and fades. Audio is processed locally with FFmpeg. No music is downloaded automatically.
- **Publishing assets:** Per-chapter and selection SRT/WebVTT captions, chapter text, YouTube chapter timestamps and description, JSON render manifest, optional combined MP3/M4A, optional ZIP of production assets (not the MP4).
- **Quality report:** CSV checks source-versus-timing token equality, invalid timing intervals, peak/RMS levels, clipped samples and approximate longest quiet interval. These are signal/timing diagnostics, not verification of actual spoken words.
- **Cell 9 — Dashboard:** Inspect which chapter audio, timings, covers and videos exist, and download generated production assets. File presence is not a guarantee of valid or current content.

For a first render, use a single chapter and a 10-second preview. To use saved narration in a running Colab session, update the repository with `git -C /content/audiobooks pull --ff-only` and copy the updated Cell 7/8/9 code from the notebook into that session. Opening a fresh notebook/runtime may require recovering saved project state from Google Drive. Long projects can exceed Colab runtime/storage limits; large ZIP and MP4 downloads may need Drive.

Only use books, music and images you have permission to publish. Download your results before disconnecting the runtime.
