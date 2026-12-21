import csv
import json
import logging
import sys
from collections import Counter
from pathlib import Path

from app import create_app
from models import Course, Location, Student, Term, db


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SEED_JSON = PROJECT_ROOT / "data" / "seed-3c.json"
STUDENT_CSV = PROJECT_ROOT / "data" / "mahasiswa.csv"
STUDENT_EXAMPLE_CSV = PROJECT_ROOT / "data" / "mahasiswa.example.csv"

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("seed")


def _clean(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def seed_database(seed_json=SEED_JSON, student_csv=STUDENT_CSV):
    student_csv = Path(student_csv)
    if not student_csv.is_file():
        if not STUDENT_EXAMPLE_CSV.is_file():
            raise FileNotFoundError(
                f"File mahasiswa '{student_csv}' dan file contoh "
                f"'{STUDENT_EXAMPLE_CSV}' tidak ditemukan."
            )
        logger.warning(
            "File mahasiswa '%s' tidak ditemukan; memakai CSV contoh '%s'. "
            "Isi data/mahasiswa.csv untuk memuat roster kelas.",
            student_csv,
            STUDENT_EXAMPLE_CSV,
        )
        student_csv = STUDENT_EXAMPLE_CSV

    with open(seed_json, "r", encoding="utf-8") as source:
        seed = json.load(source)

    term_data = seed["term"]
    term = (
        Term.query.filter_by(
            name=_clean(term_data["name"]),
            class_name=_clean(term_data["class"]),
        ).first()
    )
    if term is None:
        term = Term(
            name=_clean(term_data["name"]),
            class_name=_clean(term_data["class"]),
            meetings_per_course=int(term_data["meetings_per_course"]),
            is_active=True,
        )
        db.session.add(term)
        db.session.flush()
    else:
        term.meetings_per_course = int(term_data["meetings_per_course"])
        term.is_active = True

    location_data = seed["location"]
    location = Location.query.filter_by(term_id=term.id, name=_clean(location_data["name"])).first()
    if location is None:
        location = Location.query.filter_by(term_id=term.id).first()
        if location is None:
            location = Location(
                term_id=term.id,
                name=_clean(location_data["name"]),
                lat=location_data.get("lat"),
                lng=location_data.get("lng"),
                radius_m=int(location_data.get("radius_m", 200)),
            )
            db.session.add(location)
        else:
            location.name = _clean(location_data["name"])
            location.lat = location_data.get("lat")
            location.lng = location_data.get("lng")
            location.radius_m = int(location_data.get("radius_m", 200))
    else:
        location.lat = location_data.get("lat")
        location.lng = location_data.get("lng")
        location.radius_m = int(location_data.get("radius_m", 200))

    course_rows = seed["courses"]
    code_counts = Counter(_clean(row.get("code")) for row in course_rows)
    code_counts.pop(None, None)
    for code, count in code_counts.items():
        if count > 1:
            logger.warning("Kode mata kuliah ganda '%s' ditemukan pada %d baris; tidak digabungkan.", code, count)

    course_count = 0
    for row in course_rows:
        code = _clean(row.get("code"))
        name = _clean(row["name"])
        if not name:
            logger.warning("Baris mata kuliah tanpa nama dilewati.")
            continue

        verification = _clean(row.get("needs_verification"))
        if verification:
            logger.warning("Mata kuliah '%s' perlu diverifikasi: %s", name, verification)

        course = Course.query.filter_by(term_id=term.id, code=code, name=name).first()
        if course is None:
            course = Course(
                term_id=term.id,
                code=code,
                name=name,
                sks=row.get("sks"),
                lecturer=_clean(row.get("lecturer")),
                day=_clean(row.get("day")),
                time_text=_clean(row.get("time")),
                room=_clean(row.get("room")),
                first_meeting_no=int(row.get("first_meeting_no", 1)),
            )
            db.session.add(course)
            course_count += 1
        else:
            course.sks = row.get("sks")
            course.lecturer = _clean(row.get("lecturer"))
            course.day = _clean(row.get("day"))
            course.time_text = _clean(row.get("time"))
            course.room = _clean(row.get("room"))
            course.first_meeting_no = int(row.get("first_meeting_no", 1))

    student_count = 0
    csv_names = set()
    with open(student_csv, "r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        for row in reader:
            name = _clean(row.get("nama"))
            nim = _clean(row.get("nim"))
            if not name:
                continue
            csv_names.add(name)

            student = Student.query.filter_by(term_id=term.id, name=name).first()
            if student is None and nim:
                student = Student.query.filter_by(term_id=term.id, nim=nim).first()
            if student is None:
                student = Student(term_id=term.id, nim=nim, name=name, is_active=True)
                db.session.add(student)
                student_count += 1
            else:
                student.name = name
                student.nim = nim
                student.is_active = True

    for student in Student.query.filter_by(term_id=term.id).all():
        if student.name not in csv_names:
            student.is_active = False

    db.session.commit()
    logger.info(
        "Seed selesai: mata kuliah baru=%d, mahasiswa baru=%d, total mata kuliah=%d",
        course_count,
        student_count,
        Course.query.filter_by(term_id=term.id).count(),
    )


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        seed_database()
