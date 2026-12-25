#!/usr/bin/env python3
"""syllabus2cal: turn the deadlines in a syllabus into a calendar file.

Reads a text, Markdown or PDF syllabus, finds lines that contain a date and a
deadline word (homework, quiz, exam, ...), and writes an .ics file that Google
Calendar, Outlook and Apple Calendar can import.

Design rule: never guess silently. Anything ambiguous is flagged for review,
and dated lines that were left out are listed.
"""

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun",
               "jul", "aug", "sep", "oct", "nov", "dec"]

# Three date styles: 2027-01-20, 1/20 or 1/20/27, and Jan 20 or January 20, 2027.
# Month names are spelled out so that "Marketing 5" is not read as March 5.
DATE_RE = re.compile(r"""
    \b(?P<iso_y>\d{4})-(?P<iso_m>\d{1,2})-(?P<iso_d>\d{1,2})\b
  | (?<![\d/])(?P<num_m>\d{1,2})/(?P<num_d>\d{1,2})
    (?:/(?P<num_y>\d{4}|\d{2}))?(?![\d/])
  | \b(?P<name>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?
       |july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?
       |dec(?:ember)?)\.?\s+
    (?P<name_d>\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(?P<name_y>20\d{2})\b)?
""", re.IGNORECASE | re.VERBOSE)

CLOCK = r"(?:1[0-2]|0?[1-9])(?::[0-5]\d)?"
TIME_RE = re.compile(
    r"\b(?P<h>1[0-2]|0?[1-9])(?::(?P<m>[0-5]\d))?\s*(?P<ap>[ap])\.?m\b\.?"
    r"|\b(?P<word>noon|midnight)\b", re.IGNORECASE)
TIME_RANGE_RE = re.compile(
    rf"\b{CLOCK}\s*(?:[ap]\.?m\.?)?\s*(?:-|–|—|to)\s*{CLOCK}\s*[ap]\.?m\b\.?",
    re.IGNORECASE)

# Order matters: "Final project" is a project, not an exam.
CATEGORIES = [
    ("Project", re.compile(r"\b(projects?|papers?|essays?|presentations?|reports?)\b", re.I)),
    ("Exam", re.compile(r"\b(exams?|midterms?|finals?|tests?)\b", re.I)),
    ("Quiz", re.compile(r"\b(quiz|quizzes)\b", re.I)),
    ("Assignment", re.compile(
        r"\b(homeworks?|hw\d*|assignments?|labs?|problem sets?|psets?|due|submit)\b", re.I)),
]

# Placeholders that mark where a date or time was removed from a line.
DATE_MARK, TIME_MARK = "\x00", "\x01"
WEEKDAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?"
CONNECTOR = r"(?:due(?:\s+date)?|by|at|on|before|is|are|assigned|released)"


@dataclass
class Deadline:
    title: str
    category: str
    day: date
    at: time | None
    line_no: int
    source: str
    flags: list[str] = field(default_factory=list)


def resolve_date(match, start):
    """Return the date a DATE_RE match refers to, or None if it isn't valid.

    A date without a year becomes its first occurrence in the 12 months from
    the semester start, so "Jan 10" in a fall syllabus lands in the next year.
    """
    g = match.groupdict()
    if g["iso_y"]:
        year, month, day = int(g["iso_y"]), int(g["iso_m"]), int(g["iso_d"])
    elif g["num_m"]:
        year = int(g["num_y"]) if g["num_y"] else None
        month, day = int(g["num_m"]), int(g["num_d"])
    else:
        year = int(g["name_y"]) if g["name_y"] else None
        month = MONTH_NAMES.index(g["name"][:3].lower()) + 1
        day = int(g["name_d"])

    if year is not None and year < 100:
        year += 2000
    for candidate_year in ([year] if year else [start.year, start.year + 1]):
        try:
            candidate = date(candidate_year, month, day)
        except ValueError:
            continue
        if year or start <= candidate < start + timedelta(days=365):
            return candidate
    return None


def find_time(text):
    """Return (time or None, warning or None) for text with dates removed."""
    matches = list(TIME_RE.finditer(text))
    if TIME_RANGE_RE.search(text) or len(matches) > 1:
        return None, "more than one time, saved as all-day"
    if not matches:
        return None, None
    m = matches[0]
    if m["word"]:
        # "Due midnight" normally means the end of that day.
        return (time(12, 0) if m["word"].lower() == "noon" else time(23, 59)), None
    hour = int(m["h"]) % 12 + (12 if m["ap"].lower() == "p" else 0)
    return time(hour, int(m["m"] or 0)), None


def clean_title(line):
    """Strip dates, times and joining words, leaving the name of the work."""
    text = DATE_RE.sub(DATE_MARK, line)
    text = TIME_RANGE_RE.sub(TIME_MARK, text)
    text = TIME_RE.sub(TIME_MARK, text)
    marks = f"[{DATE_MARK}{TIME_MARK}]"
    text = re.sub(rf"\b{WEEKDAY}[.,]?\s*(?={DATE_MARK})", "", text, flags=re.I)
    text = re.sub(rf"(?:\b{CONNECTOR}\b[\s:,]*)+(?={marks})", "", text, flags=re.I)
    text = re.sub(rf"{marks}|[|*#]", " ", text)
    text = re.sub(r"\(\s*[,;]?\s*\)", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,;:.])", r"\1", text)
    text = text.strip(" \t-–—:;,.•")
    text = re.sub(r"^due\b[\s:]*|[\s:,(]*\bdue$", "", text, flags=re.I)
    # "Apr 20 and Apr 22" leaves a joining word behind once the dates are gone.
    text = re.sub(r"(?:[\s,&]|\b(?:and|or)\b)+$", "", text, flags=re.I)
    return text.strip(" -–—:;,.")


def categorize(line):
    for name, pattern in CATEGORIES:
        if pattern.search(line):
            return name
    return None


def parse_line(line, line_no, start):
    """Return a Deadline for a line that contains a valid date, else None."""
    dates = [(m, d) for m in DATE_RE.finditer(line)
             if (d := resolve_date(m, start)) is not None]
    if not dates:
        return None

    flags = []
    chosen = dates[0][1]
    if len({d for _, d in dates}) > 1:
        due = [m.end() for m in re.finditer(r"\bdue\b", line, re.I)]
        after_due = [d for m, d in dates if due and m.start() >= due[-1]]
        if after_due:
            chosen = after_due[0]
        else:
            flags.append("more than one date, used the first")

    at, warning = find_time(DATE_RE.sub(" ", line))
    if warning:
        flags.append(warning)

    category = categorize(line) or "Other"
    title = clean_title(line)
    if not title:
        title = category
        flags.append("no title found")
    return Deadline(title, category, chosen, at, line_no, line.strip(), flags)


def parse_syllabus(text, start, include_all=False):
    """Return (deadlines sorted by date, dated lines that were left out)."""
    deadlines, skipped, seen = [], [], set()
    for line_no, line in enumerate(text.splitlines(), 1):
        item = parse_line(line, line_no, start)
        if item is None:
            continue
        if item.category == "Other" and not include_all:
            skipped.append(item)
            continue
        key = (item.title.lower(), item.day)
        if key not in seen:
            seen.add(key)
            deadlines.append(item)
    deadlines.sort(key=lambda d: (d.day, d.at or time(0, 0)))
    return deadlines, skipped


def ics_escape(text):
    return (text.replace("\\", "\\\\").replace(";", "\\;")
                .replace(",", "\\,").replace("\n", "\\n"))


def fold(line):
    """Fold to 75 bytes per line (RFC 5545) without splitting a character."""
    parts, current, size = [], "", 0
    for ch in line:
        width = len(ch.encode("utf-8"))
        if size + width > 75:
            parts.append(current)
            current, size = " ", 1
        current += ch
        size += width
    return "\r\n".join(parts + [current])


def to_ics(deadlines, course="", remind_days=1):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//syllabus2cal//EN"]
    for d in deadlines:
        summary = f"{course}: {d.title}" if course else d.title
        # The same deadline always gets the same ID, so calendar apps that
        # match on UID can update it on re-import instead of duplicating it.
        uid = hashlib.sha256(f"{course}|{d.title}|{d.day}".encode()).hexdigest()[:24]
        lines += ["BEGIN:VEVENT", f"UID:{uid}@syllabus2cal", f"DTSTAMP:{stamp}"]
        if d.at is None:
            lines += [f"DTSTART;VALUE=DATE:{d.day:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{d.day + timedelta(days=1):%Y%m%d}"]
        else:
            moment = datetime.combine(d.day, d.at)
            if d.category in ("Exam", "Quiz"):  # the time is when it starts
                begin, end = moment, moment + timedelta(hours=1)
            else:                               # the time is the cutoff
                begin, end = moment - timedelta(minutes=30), moment
            lines += [f"DTSTART:{begin:%Y%m%dT%H%M%S}", f"DTEND:{end:%Y%m%dT%H%M%S}"]
        note = f"From syllabus line {d.line_no}: {d.source}"
        if d.flags:
            note = f"CHECK: {'; '.join(d.flags)}\n{note}"
        lines += [f"SUMMARY:{ics_escape(summary)}",
                  f"DESCRIPTION:{ics_escape(note)}",
                  f"CATEGORIES:{d.category}"]
        if remind_days > 0:
            lines += ["BEGIN:VALARM", "ACTION:DISPLAY",
                      f"DESCRIPTION:{ics_escape(summary)}",
                      f"TRIGGER:-P{remind_days}D", "END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(line) for line in lines) + "\r\n"


def read_syllabus(path):
    if path.suffix.lower() != ".pdf":
        return path.read_text(encoding="utf-8-sig")
    try:
        from pypdf import PdfReader
    except ImportError:
        sys.exit("Reading PDFs needs one extra package: pip install pypdf")
    return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)


def print_report(deadlines, skipped):
    for d in deadlines:
        clock = d.at.strftime("%H:%M") if d.at else "all day"
        mark = "  <- CHECK: " + "; ".join(d.flags) if d.flags else ""
        print(f"{d.day:%a %Y-%m-%d}  {clock:<7}  {d.category:<10}  {d.title}{mark}")
    if skipped:
        print("\nDated lines left out (add them with --all):")
        for d in skipped:
            print(f"  line {d.line_no}: {d.source}")
    flagged = sum(bool(d.flags) for d in deadlines)
    print(f"\nFound: {len(deadlines)}  To check: {flagged}  Left out: {len(skipped)}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Turn syllabus deadlines into a calendar file.")
    parser.add_argument("syllabus", type=Path, help=".txt, .md or .pdf file")
    parser.add_argument("--start", type=date.fromisoformat, default=date.today(),
                        help="first day of the semester, YYYY-MM-DD (default: today)")
    parser.add_argument("--course", default="", help='name put before each event, e.g. "CSCI 305"')
    parser.add_argument("-o", "--output", type=Path, help="default: the syllabus name with .ics")
    parser.add_argument("--remind", type=int, default=1, metavar="DAYS",
                        help="days before to remind you, 0 for none (default: 1)")
    parser.add_argument("--all", action="store_true", help="include every line with a date")
    parser.add_argument("--dry-run", action="store_true", help="show the results, write nothing")
    args = parser.parse_args(argv)

    if not args.syllabus.is_file():
        parser.error(f"file not found: {args.syllabus}")
    deadlines, skipped = parse_syllabus(read_syllabus(args.syllabus), args.start, args.all)
    print_report(deadlines, skipped)
    if not deadlines:
        return 1
    if not args.dry_run:
        output = args.output or args.syllabus.with_suffix(".ics")
        output.write_bytes(to_ics(deadlines, args.course, args.remind).encode("utf-8"))
        print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
