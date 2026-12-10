import os
import unittest
from pypdf import PdfWriter, PdfReader
from pdf_core import (
    parse_page_ranges,
    extract_pdf_pages,
    indices_to_range_string,
    merge_pdfs,
    get_pdf_page_count,
)


class TestPdfCore(unittest.TestCase):

    def test_parse_valid_ranges(self):
        max_p = 50
        self.assertEqual(parse_page_ranges("1, 3, 5", max_p), [0, 2, 4])
        self.assertEqual(parse_page_ranges("1-5", max_p), [0, 1, 2, 3, 4])
        self.assertEqual(parse_page_ranges("1-3, 5, 8-10", max_p), [0, 1, 2, 4, 7, 8, 9])
        self.assertEqual(parse_page_ranges(" 5 - 7 , 2 ", max_p), [1, 4, 5, 6])
        self.assertEqual(parse_page_ranges("1, 2, 1-3", max_p), [0, 1, 2])

    def test_indices_to_range_string(self):
        self.assertEqual(indices_to_range_string([0, 2, 4]), "1, 3, 5")
        self.assertEqual(indices_to_range_string([0, 1, 2, 3, 4]), "1-5")
        self.assertEqual(indices_to_range_string([0, 1, 2, 4, 7, 8, 9]), "1-3, 5, 8-10")
        self.assertEqual(indices_to_range_string([]), "")

    def test_parse_invalid_ranges(self):
        max_p = 10
        with self.assertRaises(ValueError):
            parse_page_ranges("", max_p)
        with self.assertRaises(ValueError):
            parse_page_ranges("abc", max_p)
        with self.assertRaises(ValueError):
            parse_page_ranges("10-5", max_p)
        with self.assertRaises(ValueError):
            parse_page_ranges("0", max_p)
        with self.assertRaises(ValueError):
            parse_page_ranges("15", max_p)
        with self.assertRaises(ValueError):
            parse_page_ranges("1-20", max_p)

    def test_pdf_extraction(self):
        test_in = "test_input.pdf"
        test_out = "test_output.pdf"

        try:
            writer = PdfWriter()
            for _ in range(5):
                writer.add_blank_page(width=100, height=100)
            with open(test_in, "wb") as f:
                writer.write(f)

            pages = parse_page_ranges("2, 4", 5)
            success, msg = extract_pdf_pages(test_in, test_out, pages)
            self.assertTrue(success)

            reader = PdfReader(test_out)
            self.assertEqual(len(reader.pages), 2)

        finally:
            if os.path.exists(test_in):
                os.remove(test_in)
            if os.path.exists(test_out):
                os.remove(test_out)

    def test_merge_pdfs_preserves_order_and_progress(self):
        pdf_a = "test_merge_a.pdf"
        pdf_b = "test_merge_b.pdf"
        pdf_out = "test_merge_out.pdf"
        progress_events = []

        try:
            writer_a = PdfWriter()
            writer_a.add_blank_page(width=100, height=100)
            writer_a.add_blank_page(width=100, height=100)
            with open(pdf_a, "wb") as f:
                writer_a.write(f)

            writer_b = PdfWriter()
            writer_b.add_blank_page(width=200, height=200)
            with open(pdf_b, "wb") as f:
                writer_b.write(f)

            self.assertEqual(get_pdf_page_count(pdf_a), 2)
            self.assertEqual(get_pdf_page_count(pdf_b), 1)

            success, msg = merge_pdfs(
                [pdf_a, pdf_b],
                pdf_out,
                progress_callback=lambda cur, tot: progress_events.append((cur, tot)),
            )
            self.assertTrue(success, msg)
            self.assertEqual(progress_events, [(1, 3), (2, 3), (3, 3)])

            reader = PdfReader(pdf_out)
            self.assertEqual(len(reader.pages), 3)
            self.assertEqual(float(reader.pages[0].mediabox.width), 100.0)
            self.assertEqual(float(reader.pages[1].mediabox.width), 100.0)
            self.assertEqual(float(reader.pages[2].mediabox.width), 200.0)

        finally:
            for p in (pdf_a, pdf_b, pdf_out):
                if os.path.exists(p):
                    os.remove(p)

    def test_merge_pdfs_requires_at_least_two_files(self):
        success, _ = merge_pdfs(["only_one.pdf"], "out.pdf")
        self.assertFalse(success)
        success_empty, _ = merge_pdfs([], "out.pdf")
        self.assertFalse(success_empty)


if __name__ == "__main__":
    unittest.main()
