import io
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, time
from pathlib import Path

from syllabus2cal import fold, main, parse_line, parse_syllabus, to_ics

START = date(2027, 1, 11)


def parse(line, start=START):
    return parse_line(line, 1, start)


class DateTests(unittest.TestCase):
    def test_supported_formats(self):
        for text in ("2027-01-20", "1/20", "1/20/27", "1/20/2027", "Jan 20",
                     "Jan. 20th", "January 20, 2027"):
            with self.subTest(text):
                self.assertEqual(parse(f"Homework 1 due {text}").day, date(2027, 1, 20))

    def test_missing_year_rolls_over(self):
        self.assertEqual(parse("Final exam Jan 10", date(2026, 8, 24)).day, date(2027, 1, 10))

    def test_not_dates(self):
        for text in ("Marketing 5 homework", "Homework help is 24/7", "Quiz 2/30"):
            with self.subTest(text):
                self.assertIsNone(parse(text))

    def test_due_date_wins_over_assigned_date(self):
        item = parse("Homework 1 assigned 1/20, due 1/27")
        self.assertEqual(item.day, date(2027, 1, 27))
        self.assertEqual(item.flags, [])

    def test_ambiguous_dates_are_flagged(self):
        self.assertTrue(parse("Project presentations Apr 20 and Apr 22").flags)


class TimeTests(unittest.TestCase):
    def test_times(self):
        cases = {"11:59 PM": time(23, 59), "5pm": time(17, 0), "12:00 a.m.": time(0, 0),
                 "noon": time(12, 0), "midnight": time(23, 59)}
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(parse(f"Lab 2 due Jan 20 at {text}").at, expected)

    def test_range_is_flagged_not_guessed(self):
        for text in ("2:00-4:00 PM", "2 PM - 4 PM"):
            with self.subTest(text):
                item = parse(f"Final exam May 5, {text}")
                self.assertIsNone(item.at)
                self.assertTrue(item.flags)


class TitleAndCategoryTests(unittest.TestCase):
    def test_titles(self):
        cases = {
            "- Homework 1 due by 11:59 PM on Wednesday, Jan 20": "Homework 1",
            "Lab on Buffer Overflows due 2/3": "Lab on Buffer Overflows",
            "| Jan 20 | Quiz 1 |": "Quiz 1",
            "Midterm Exam (March 3)": "Midterm Exam",
            "Project presentations Apr 20 and Apr 22": "Project presentations",
        }
        for line, title in cases.items():
            with self.subTest(line):
                self.assertEqual(parse(line).title, title)

    def test_final_project_is_not_an_exam(self):
        self.assertEqual(parse("Final project due May 1").category, "Project")
        self.assertEqual(parse("Final exam May 5").category, "Exam")


class SyllabusTests(unittest.TestCase):
    def test_other_dates_are_reported_not_lost(self):
        text = "Quiz 1 Jan 25\nNo class Jan 18\nQuiz 1 Jan 25"
        deadlines, skipped = parse_syllabus(text, START)
        self.assertEqual([d.title for d in deadlines], ["Quiz 1"])
        self.assertEqual([d.source for d in skipped], ["No class Jan 18"])
        self.assertEqual(len(parse_syllabus(text, START, include_all=True)[0]), 2)


class IcsTests(unittest.TestCase):
    def test_escaping_and_all_day(self):
        ics = to_ics([parse("Essay: cats, dogs; birds due Jan 20")], "ENG 101")
        self.assertIn("SUMMARY:ENG 101: Essay: cats\\, dogs\\; birds\r\n", ics)
        self.assertIn("DTSTART;VALUE=DATE:20270120\r\n", ics)
        self.assertIn("DTEND;VALUE=DATE:20270121\r\n", ics)

    def test_cutoff_ends_at_due_time_and_exam_starts_at_it(self):
        self.assertIn("DTEND:20270120T235900", to_ics([parse("HW1 due Jan 20 11:59 PM")]))
        self.assertIn("DTSTART:20270303T100000", to_ics([parse("Exam 1 Mar 3 10:00 AM")]))

    def test_folding_keeps_text_intact(self):
        original = "SUMMARY:" + "é" * 100
        folded = fold(original)
        self.assertTrue(all(len(p.encode()) <= 75 for p in folded.split("\r\n")))
        self.assertEqual(folded.replace("\r\n ", ""), original)


class CommandLineTests(unittest.TestCase):
    def test_writes_file_and_dry_run_does_not(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            source = Path(folder) / "class.txt"
            source.write_text("Quiz 1 Jan 25\n")
            args = [str(source), "--start", "2027-01-11"]
            self.assertEqual(main(args + ["--dry-run"]), 0)
            self.assertFalse(source.with_suffix(".ics").exists())
            self.assertEqual(main(args), 0)
            self.assertTrue(source.with_suffix(".ics").exists())


if __name__ == "__main__":
    unittest.main()
