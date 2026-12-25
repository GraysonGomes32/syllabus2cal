# syllabus2cal

Turns the deadlines in a syllabus into a calendar file you can import into Google Calendar, Outlook or Apple Calendar.

Copying due dates from every syllabus into a calendar is slow, and one typo can mean a missed exam. This tool does the copying and tells you which entries need a human look.

## Use it

Needs Python 3.10 or newer. Text and Markdown files need no other packages. For PDFs, run `pip install pypdf`.

```
python syllabus2cal.py sample_syllabus.txt --start 2027-01-11 --course "CSCI 299"
```

```
Wed 2027-01-20  23:59    Assignment  Homework 1
Wed 2027-01-27  10:00    Quiz        Quiz 1
Mon 2027-02-08  17:00    Assignment  Lab on Packet Analysis
Wed 2027-03-03  10:00    Exam        Midterm Exam
Wed 2027-03-24  23:59    Assignment  Homework 2
Tue 2027-04-20  all day  Project     Project presentations  <- CHECK: more than one date, used the first
Wed 2027-04-28  12:00    Project     Final project report
Wed 2027-05-05  all day  Exam        Final exam  <- CHECK: more than one time, saved as all-day

Dated lines left out (add them with --all):
  line 7: - First day of class: Monday, Jan 11
  line 8: - No class Monday, Jan 18

Found: 8  To check: 2  Left out: 2
```

| Option | What it does |
| --- | --- |
| `--start YYYY-MM-DD` | First day of the semester, used to work out missing years |
| `--course NAME` | Puts the course name before each event |
| `--remind DAYS` | Reminder this many days before (default 1, 0 for none) |
| `--all` | Includes every line with a date, such as holidays |
| `--dry-run` | Shows the results without writing a file |
| `-o FILE` | Chooses the output file |

## Design decisions

- **It doesn't guess silently.** Lines with several dates or times are flagged, and dated lines it skipped are listed.
- **Missing years come from the semester start.** "Jan 10" in a fall syllabus becomes January of the next year.
- **Due times are cutoffs.** Homework due at 11:59 PM is a 30-minute block ending then. Exams and quizzes start at the listed time and last an hour.
- **Event IDs are stable.** The same deadline always gets the same ID, so calendar apps that match on it can update rather than duplicate.
- **It runs locally.** Your syllabus is never uploaded.

## Limits

- The date and the name of the work must be on the same line, so some PDF tables won't parse.
- Scanned PDFs need OCR first.
- Dates are read in US order (month/day).
- "Week 3" and "every Friday" are not understood.
- Always compare the output with the syllabus.

## Tests

```
python -m unittest -v
```

GitHub Actions runs them on every push.
