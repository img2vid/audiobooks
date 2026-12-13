import tempfile
import unittest
import zipfile
from pathlib import Path

from studio_core import extract

class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, data):
        p = self.root / name
        p.write_bytes(data)
        return p

    def test_utf8_txt(self):
        self.assertEqual(extract(self.write("book.TXT", "A café.\nবাংলা".encode("utf-8"))), "A café.\nবাংলা")

    def test_utf16_txt(self):
        self.assertEqual(extract(self.write("book.txt", "Hello 世界".encode("utf-16"))), "Hello 世界")

    def test_utf32_txt(self):
        self.assertEqual(extract(self.write("book.txt", "Hello 世界".encode("utf-32"))), "Hello 世界")

    def test_legacy_encoding(self):
        self.assertEqual(extract(self.write("book.txt", "A café — yes.".encode("cp1252")), encoding="cp1252"), "A café — yes.")

    def test_extensionless_text(self):
        self.assertEqual(extract(self.write("book", b"Plain text")), "Plain text")

    def test_unknown_text_extension(self):
        self.assertEqual(extract(self.write("book.custom", b"Plain text")), "Plain text")

    def test_csv(self):
        self.assertEqual(extract(self.write("book.csv", b'a,b\n1,2')), "a | b\n1 | 2")

    def test_html(self):
        self.assertEqual(extract(self.write("book.html", b"<html><body><p>Hello</p><script>bad</script></body></html>")), "Hello")

    def test_docx_detected_by_content(self):
        p = self.root / "renamed.data"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>')
        self.assertEqual(extract(p), "Hello")

    def test_binary_rejected(self):
        with self.assertRaises(ValueError):
            extract(self.write("book.bin", b"\x7fELF\x00\x01\x02\x00"))

if __name__ == "__main__":
    unittest.main()
