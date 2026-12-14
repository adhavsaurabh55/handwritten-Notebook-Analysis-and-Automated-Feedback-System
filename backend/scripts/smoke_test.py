"""Quick live check of a RUNNING backend (standard library only).

    python -m scripts.smoke_test            # defaults to http://localhost:8000
    python -m scripts.smoke_test http://localhost:8000

Logs in with the demo accounts, grades typed answers, uploads each demo PDF, waits for grading, reviews one as the
teacher and fetches analytics. Exit code 0 = everything worked.
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
DEMO = Path(__file__).resolve().parents[2] / "demo_data"
failures = []


def call(method, path, body=None, token=None, raw=None, content_type="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", content_type)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = response.read()
            return response.status, (json.loads(payload) if payload[:1] in (b"{", b"[") else payload)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()[:300]


def check(name, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {name} {detail}")
    if not condition:
        failures.append(name)


def multipart(fields, file_field, filename, content):
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        "Content-Type: application/pdf\r\n\r\n".encode() + content + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def main():
    status, system = call("GET", "/system/status")
    check("backend reachable", status == 200, BASE)
    if status != 200:
        sys.exit("Backend is not running. Start it first (see README).")
    print("   grader:", system["grader"]["active_grader"], "| embeddings:", system["embeddings"])
    for _ in range(120):  # wait for the first-run syllabus indexing
        _, system = call("GET", "/system/status")
        if not system["syllabusIndexing"]:
            break
        time.sleep(1)
    ready = {name: info["ready"] for name, info in system["syllabus"].items()}
    check("syllabus indexed", all(ready.values()), str(ready))

    _, student = call("POST", "/auth/login", {"email": "student@demo.com", "password": "Student@123"})
    _, teacher = call("POST", "/auth/login", {"email": "teacher@demo.com", "password": "Teacher@123"})
    check("demo logins", isinstance(student, dict) and isinstance(teacher, dict))
    st, te = student["token"], teacher["token"]

    _, good = call("POST", "/evaluate", {"student_answer": "Papa is searching for his spectacles.", "question": "What is Papa searching for?", "subject": "english"}, st)
    _, bad = call("POST", "/evaluate", {"student_answer": "Papa is searching for his goat.", "question": "What is Papa searching for?", "subject": "english"}, st)
    check("typed answer grading", good["marks_obtained"] > bad["marks_obtained"], f"(good {good['marks_obtained']} vs wrong {bad['marks_obtained']})")

    code, models = call("GET", "/models")
    check("model list", code == 200 and {m["id"] for m in models["models"]} == {"auto", "microsoft", "meta", "rule_based"},
          str({m["id"]: m["status"] for m in models["models"]}))
    code, taught = call("POST", "/evaluate", {"student_answer": "Papa is searching for his spectacles.", "question": "What is Papa searching for?",
                                              "subject": "auto", "max_marks": 2, "model": "rule_based"}, st)
    check("auto subject + 2-mark question", code == 200 and taught["maximum_marks"] == 2 and taught["identified"]["subject"] == "english",
          f"-> {taught.get('marks_obtained')}/2")

    submissions = {}
    for name, subject, chapter in [
        ("english_good_answers.pdf", "english", "Papa's Spectacles"),
        ("evs_super_senses.pdf", "evs", "Super Senses"),
        ("maths_arithmetic.pdf", "maths", "Fractions"),
        ("scanned_evs_sample.pdf", "evs", "Super Senses"),
    ]:
        body, content_type = multipart({"subject": subject, "chapter": chapter}, "file", name, (DEMO / name).read_bytes())
        code, response = call("POST", "/student/upload", token=st, raw=body, content_type=content_type)
        check(f"upload {name}", code == 202, str(response)[:80] if code != 202 else "")
        if code == 202:
            submissions[name] = response["submission_id"]
    for name, sid in submissions.items():
        for _ in range(240):
            _, state = call("GET", f"/student/submissions/{sid}/status", token=st)
            if state["status"] != "PROCESSING":
                break
            time.sleep(0.5)
        _, result = call("GET", f"/student/feedback/{sid}", token=st)
        check(f"graded {name}", result["status"] == "COMPLETED", f"-> {result['marks']}/{result['max_marks']} via {result['ocr_method']} ({result['ocr_confidence']})")
    if submissions:
        sid = next(iter(submissions.values()))
        code, reviewed = call("PUT", f"/teacher/submissions/{sid}/review", {"marks": 4, "comment": "smoke test"}, te)
        check("teacher review", code == 200 and reviewed["final_marks"] == 4)
    code, analytics = call("GET", "/teacher/analytics", token=te)
    check("analytics", code == 200 and analytics["completedCount"] >= 1, f"avg {analytics.get('average')}%")
    code, report = call("GET", "/teacher/plagiarism", token=te)
    check("similarity check", code == 200)
    code, csv_data = call("GET", "/teacher/reports/export.csv", token=te)
    check("csv export", code == 200 and b"submission_id" in csv_data)
    print("\nALL CHECKS PASSED" if not failures else f"\n{len(failures)} CHECK(S) FAILED: {failures}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
