import time

import pytest


def _upload(client, headers, pdf, subject="english", chapter="Papa's Spectacles", question=""):
    with open(pdf, "rb") as handle:
        response = client.post(
            "/student/upload", headers=headers, files={"file": (pdf.name, handle, "application/pdf")},
            data={"subject": subject, "chapter": chapter, "question": question},
        )
    return response


def _wait(client, headers, submission_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = client.get(f"/student/submissions/{submission_id}/status", headers=headers).json()
        if status["status"] != "PROCESSING":
            return status
        time.sleep(0.2)
    raise AssertionError("submission never finished")


# ---------------- auth
def test_root_and_status(client):
    assert client.get("/").json()["docs"] == "/docs"
    body = client.get("/system/status").json()
    assert body["status"] == "ok" and body["grader"]["active_grader"] == "heuristic"
    assert set(body["syllabus"]) == {"english", "maths", "evs"}


def test_register_login_roles_and_invite_code(client, student_headers, teacher_headers):
    assert client.post("/auth/login", json={"email": "ASHA@test.com", "password": "Passw0rd!"}).status_code == 200
    assert client.post("/auth/login", json={"email": "asha@test.com", "password": "wrong"}).status_code == 401
    dup = client.post("/auth/register", json={"name": "x", "email": "asha@test.com", "password": "Passw0rd!"})
    assert dup.status_code == 400
    no_code = client.post("/auth/register", json={"name": "T", "email": "t2@test.com", "password": "Passw0rd!", "role": "teacher"})
    assert no_code.status_code == 403
    short = client.post("/auth/register", json={"name": "T", "email": "t3@test.com", "password": "short"})
    assert short.status_code == 422
    assert client.get("/student/marks", headers=teacher_headers).status_code == 403
    assert client.get("/teacher/dashboard", headers=student_headers).status_code == 403
    assert client.get("/student/marks").status_code == 401


def test_token_has_long_expiry(client):
    import jwt
    from api import auth

    token = auth.create_access_token({"sub": "1", "role": "student"})
    payload = jwt.decode(token, auth.SECRET_KEY, algorithms=["HS256"])
    assert payload["exp"] - time.time() > 6 * 24 * 3600  # was 15 minutes in the original code


# ---------------- quick check (typed answers)
def test_evaluate_requires_login_and_grades(client, student_headers):
    body = {"student_answer": "Papa is searching for his spectacles.", "question": "What is Papa searching for?", "subject": "english"}
    assert client.post("/evaluate", json=body).status_code == 401
    ok = client.post("/evaluate", json=body, headers=student_headers)
    assert ok.status_code == 200 and ok.json()["marks_obtained"] >= 4 and ok.json()["model_source"] == "heuristic"
    assert client.post("/evaluate", json={**body, "subject": "history"}, headers=student_headers).status_code == 422
    assert client.post("/evaluate", json={**body, "question": ""}, headers=student_headers).status_code == 422


# ---------------- full student -> teacher workflow
def test_full_workflow_typed_pdf(client, student_headers, teacher_headers, demo_dir):
    response = _upload(client, student_headers, demo_dir / "english_good_answers.pdf")
    assert response.status_code == 202, response.text
    sid = response.json()["submission_id"]
    assert _wait(client, student_headers, sid)["status"] == "COMPLETED"
    result = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    assert result["ocr_method"] == "text_layer" and result["ocr_confidence"] == 1.0
    assert result["max_marks"] == 6 and [a["maximum_marks"] for a in result["evaluation"]["answers"]] == [1, 3, 2]  # "(n marks)" tags
    marks = [a["marks_obtained"] for a in result["evaluation"]["answers"]]
    assert marks[0] >= 1 and result["marks"] >= 4  # the good sheet scores well
    weak_id = _upload(client, student_headers, demo_dir / "english_weak_answers.pdf").json()["submission_id"]
    assert _wait(client, student_headers, weak_id)["status"] == "COMPLETED"
    assert client.get(f"/student/feedback/{weak_id}", headers=student_headers).json()["marks"] < result["marks"] - 3

    # another student cannot see it
    other = client.post("/auth/register", json={"name": "Z", "email": "z@test.com", "password": "Passw0rd!"}).json()
    other_headers = {"Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/student/feedback/{sid}", headers=other_headers).status_code == 404

    # teacher sees it, reviews it
    rows = client.get("/teacher/class-results", headers=teacher_headers).json()
    assert any(r["id"] == sid and r["student_name"] == "Asha Student" for r in rows)
    bad = client.put(f"/teacher/submissions/{sid}/review", headers=teacher_headers, json={"marks": 7})
    assert bad.status_code == 422
    bad = client.put(f"/teacher/submissions/{sid}/review", headers=teacher_headers, json={"marks": 7.3})
    assert bad.status_code == 422
    done = client.put(f"/teacher/submissions/{sid}/review", headers=teacher_headers, json={"marks": 4.5, "comment": "Good effort"})
    assert done.status_code == 200 and done.json()["final_marks"] == 4.5 and done.json()["reviewed_by"] == "Meena Teacher"
    mine = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    assert mine["teacher_comment"] == "Good effort" and mine["teacher_marks"] == 4.5 and mine["final_marks"] == 4.5
    assert client.get(f"/teacher/submissions/{sid}/pdf", headers=teacher_headers).headers["content-type"] == "application/pdf"
    assert client.get(f"/teacher/submissions/{sid}/pdf", headers=student_headers).status_code == 403

    # dashboards and analytics use the teacher's final marks
    dash = client.get("/student/dashboard", headers=student_headers).json()
    assert dash["totalSubmissions"] >= 1 and dash["averageScore"] > 0
    analytics = client.get("/teacher/analytics", headers=teacher_headers).json()
    assert analytics["aiTeacherAgreement"]["reviewedCount"] >= 1 and analytics["bySubject"]
    assert sum(analytics["distribution"].values()) == analytics["completedCount"]
    csv_text = client.get("/teacher/reports/export.csv", headers=teacher_headers).text
    assert "submission_id" in csv_text and "Asha Student" in csv_text
    summary = client.get("/teacher/reports/summary", headers=teacher_headers).json()
    assert summary["students"] and summary["students"][0]["name"]


def test_upload_validation(client, student_headers, demo_dir, tmp_path):
    pdf = demo_dir / "english_good_answers.pdf"
    with open(pdf, "rb") as handle:  # no subject-context
        r = client.post("/student/upload", headers=student_headers, files={"file": ("a.pdf", handle, "application/pdf")}, data={"subject": "english"})
    assert r.status_code == 202
    assert _wait(client, student_headers, r.json()["submission_id"])["status"] == "COMPLETED"
    assert _upload(client, student_headers, pdf, subject="history").status_code == 422
    fake = tmp_path / "fake.pdf"
    fake.write_bytes(b"this is not a pdf at all")
    assert _upload(client, student_headers, fake).status_code == 422
    txt = tmp_path / "a.txt"
    txt.write_text("hello")
    with open(txt, "rb") as handle:
        r = client.post("/student/upload", headers=student_headers, files={"file": ("a.txt", handle, "text/plain")},
                        data={"subject": "english", "chapter": "x"})
    assert r.status_code == 422


def test_image_upload_is_ocrd_and_original_bytes_are_preserved(client, student_headers, teacher_headers, tmp_path, monkeypatch):
    from PIL import Image

    from api.routes import student as student_routes
    from src.ocr import OCRResult, PageResult

    class ImageReader:
        def read_image(self, path):
            assert path.lower().endswith(".png")
            return OCRResult([PageResult(1, "Q1: What is Papa searching for?\nAnswer: Papa is searching for his spectacles.", 0.9, "trocr")])

    monkeypatch.setattr(student_routes.services, "get_reader", lambda: ImageReader())
    image_path = tmp_path / "answer.png"
    Image.new("RGB", (80, 60), "white").save(image_path, format="PNG")
    original = image_path.read_bytes()
    with image_path.open("rb") as handle:
        response = client.post(
            "/student/upload",
            headers=student_headers,
            files={"file": ("answer.png", handle, "image/png")},
            data={"subject": "english", "chapter": "Papa's Spectacles"},
        )
    assert response.status_code == 202, response.text
    submission_id = response.json()["submission_id"]
    assert _wait(client, student_headers, submission_id)["status"] == "COMPLETED"
    result = client.get(f"/student/feedback/{submission_id}", headers=student_headers).json()
    assert result["ocr_method"] == "trocr"
    assert result["evaluation"]["answers"][0]["question_number"] == 1

    page = client.get(f"/student/submissions/{submission_id}/page-image?page=1", headers=student_headers)
    assert page.status_code == 200 and page.headers["content-type"] == "image/png"
    assert page.content == original and page.headers["x-page-count"] == "1"
    download = client.get(f"/teacher/submissions/{submission_id}/pdf", headers=teacher_headers)
    assert download.status_code == 200 and download.headers["content-type"] == "image/png"


def test_scanned_pdf_uses_ocr_fallback_and_flags_low_confidence(client, student_headers, teacher_headers, demo_dir, monkeypatch):
    from src.ocr import DocumentReader, OCRResult, PageResult

    monkeypatch.setattr(
        DocumentReader,
        "read_pdf",
        lambda self, path: OCRResult(
            pages=[PageResult(1, "Q1 How do animals use smell?\nAnswer: Animals use smell to find food.", 0.42, "tesseract", 2, 2)],
        ),
    )
    r = _upload(client, student_headers, demo_dir / "scanned_evs_sample.pdf", subject="evs", chapter="Super Senses")
    sid = r.json()["submission_id"]
    assert _wait(client, student_headers, sid, 120)["status"] == "COMPLETED"
    data = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    assert data["ocr_method"] in {"tesseract", "trocr"} and data["ocr_confidence"] < 0.6
    assert data["evaluation"]["ocr_confidence_warning"] is True
    dash = client.get("/teacher/dashboard", headers=teacher_headers).json()["classStats"]
    assert dash["pendingReviews"] >= 1  # low-OCR submissions are queued for teacher review


def test_scanned_pdf_real_ocr_succeeds(client, student_headers, demo_dir):
    r = _upload(client, student_headers, demo_dir / "scanned_evs_sample.pdf", subject="evs", chapter="Super Senses")
    sid = r.json()["submission_id"]
    assert _wait(client, student_headers, sid, 120)["status"] == "COMPLETED"
    data = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    assert data["ocr_method"] in {"tesseract", "trocr"}
    assert "smell" in data["extracted_text"].lower()


def test_fail_stale_submissions_recovers_orphaned_processing_only(client, student_headers, demo_dir):
    from api import database, main, models

    r = _upload(client, student_headers, demo_dir / "english_good_answers.pdf")
    completed_sid = r.json()["submission_id"]
    assert _wait(client, student_headers, completed_sid)["status"] == "COMPLETED"

    db = database.SessionLocal()
    try:
        orphan = models.Submission(student_id=1, pdf_path="orphan.pdf", subject="english", chapter="Papa's Spectacles", status="PROCESSING")
        db.add(orphan)
        db.commit()
        db.refresh(orphan)
        orphan_id = orphan.id
    finally:
        db.close()

    main.fail_stale_submissions()

    db = database.SessionLocal()
    try:
        recovered = db.query(models.Submission).filter(models.Submission.id == orphan_id).first()
        done = db.query(models.Submission).filter(models.Submission.id == completed_sid).first()
        assert recovered.status == "FAILED" and "restarted" in (recovered.error_message or "").lower()
        assert done.status == "COMPLETED"
    finally:
        db.close()


def test_unreadable_answer_needs_review_not_zero(client, student_headers, tmp_path):
    import pymupdf

    blank = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Q1: What is Papa searching for? Answer:", fontsize=12)  # label but no answer, no question given
    doc.save(blank)
    r = _upload(client, student_headers, blank, chapter="Papa's Spectacles")
    sid = r.json()["submission_id"]
    assert _wait(client, student_headers, sid)["status"] == "REVIEW_REQUIRED"
    data = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    assert data["marks"] is None and data["error_message"]  # never silently graded as zero


def test_retry_and_missing_submission(client, student_headers):
    assert client.get("/student/feedback/99999", headers=student_headers).status_code == 404
    assert client.post("/student/submissions/99999/retry", headers=student_headers).status_code == 404


# ---------------- plagiarism
def test_plagiarism_detects_identical_answers_from_different_students(client, student_headers, student2_headers, teacher_headers, demo_dir):
    ids = []
    for headers in (student_headers, student2_headers):
        sid = _upload(client, headers, demo_dir / "evs_super_senses.pdf", subject="evs", chapter="Super Senses").json()["submission_id"]
        assert _wait(client, headers, sid)["status"] == "COMPLETED"
        ids.append(sid)
    report = client.get("/teacher/plagiarism", headers=teacher_headers).json()
    pairs = [f for f in report["findings"] if {f["submission_a"], f["submission_b"]} == set(ids)]
    assert pairs and pairs[0]["risk"] in {"HIGH_RISK", "SUSPICIOUS"} and pairs[0]["student_a"] != pairs[0]["student_b"]
    assert client.get("/teacher/plagiarism", headers=student_headers).status_code == 403


# ---------------- syllabus management
def test_syllabus_document_lifecycle(client, teacher_headers, student_headers, demo_dir):
    docs = client.get("/teacher/syllabus/english/documents", headers=teacher_headers).json()["documents"]
    assert docs and all(d["subject"] == "english" for d in docs)
    assert client.get("/teacher/syllabus/english/documents", headers=student_headers).status_code == 403
    assert client.get("/teacher/syllabus/history/documents", headers=teacher_headers).status_code == 422

    with open(demo_dir / "evs_super_senses.pdf", "rb") as handle:
        created = client.post("/teacher/syllabus/evs/documents", headers=teacher_headers,
                              files={"file": ("my_chapter.pdf", handle, "application/pdf")}, data={"chapter": "My Chapter"})
    assert created.status_code == 202
    doc_id = created.json()["id"]
    for _ in range(100):  # background indexing
        listed = {d["id"]: d for d in client.get("/teacher/syllabus/evs/documents", headers=teacher_headers).json()["documents"]}
        if listed[doc_id]["status"] in {"ready", "failed"}:
            break
        time.sleep(0.1)
    assert listed[doc_id]["status"] == "ready" and listed[doc_id]["chunk_count"] > 0

    with open(demo_dir / "evs_super_senses.pdf", "rb") as handle:
        replaced = client.put(f"/teacher/syllabus/evs/documents/{doc_id}", headers=teacher_headers,
                              files={"file": ("new.pdf", handle, "application/pdf")}, data={"chapter": "Renamed"})
    assert replaced.status_code == 202
    bundled = next(d for d in client.get("/teacher/syllabus/evs/documents", headers=teacher_headers).json()["documents"] if not d["managed"])
    with open(demo_dir / "evs_super_senses.pdf", "rb") as handle:
        assert client.put(f"/teacher/syllabus/evs/documents/{bundled['id']}", headers=teacher_headers,
                          files={"file": ("x.pdf", handle, "application/pdf")}, data={"chapter": "x"}).status_code == 409
    assert client.delete(f"/teacher/syllabus/evs/documents/{doc_id}", headers=teacher_headers).status_code == 204
    assert client.delete(f"/teacher/syllabus/evs/documents/{doc_id}", headers=teacher_headers).status_code == 404
    with open(demo_dir / "evs_super_senses.pdf", "rb") as handle:  # wrong type
        bad = client.post("/teacher/syllabus/evs/documents", headers=teacher_headers,
                          files={"file": ("a.txt", handle, "text/plain")}, data={"chapter": "x"})
    assert bad.status_code == 422


# ---------------- model selection, per-question marks, subject auto-detection
def test_models_endpoint_lists_all_choices_with_reasons(client):
    body = client.get("/models").json()
    rows = {m["id"]: m for m in body["models"]}
    assert set(rows) == {"auto", "microsoft", "meta", "rule_based"}
    assert rows["rule_based"]["available"] and not rows["microsoft"]["available"] and not rows["meta"]["available"]
    assert "no adapter found" in " ".join(rows["meta"]["issues"]) and body["default"] == "rule_based"
    status = client.get("/system/status").json()
    assert status["searchBackend"] in {"faiss", "numpy"} and len(status["grader"]["models"]) == 4


def test_evaluate_with_unavailable_model_is_a_clear_409_not_a_silent_fallback(client, student_headers):
    body = {"student_answer": "Papa is searching for his spectacles.", "question": "What is Papa searching for?", "subject": "english", "model": "meta"}
    response = client.post("/evaluate", json=body, headers=student_headers)
    assert response.status_code == 409 and any(w in response.json()["detail"] for w in ("Meta", "disabled"))
    assert client.post("/evaluate", json={**body, "model": "gpt4"}, headers=student_headers).status_code == 422
    assert client.post("/evaluate", json={**body, "model": "rule_based"}, headers=student_headers).status_code == 200


def test_evaluate_with_marks_type_reference_and_auto_subject(client, student_headers):
    body = {"student_answer": "Animals can find their friends by smell.", "question": "How do animals use their sense of smell?", "subject": "auto",
            "max_marks": 2, "model": "auto"}
    result = client.post("/evaluate", json=body, headers=student_headers).json()
    assert result["identified"]["subject"] == "evs" and result["maximum_marks"] == 2 and 0 <= result["marks_obtained"] <= 2
    answer = result["answers"][0]
    assert answer["question_type"] and answer["marking_scheme"] and answer["justification"] and "evidence_confidence" in answer
    taught = client.post("/evaluate", headers=student_headers, json={**body, "subject": "evs", "reference_answer": "Animals can find their friends by smell."}).json()
    assert taught["marks_obtained"] == 2
    assert client.post("/evaluate", json={**body, "max_marks": 2.3}, headers=student_headers).status_code == 422
    assert client.post("/evaluate", json={**body, "max_marks": 0}, headers=student_headers).status_code == 422


def _typed_pdf(path, lines):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    y = 70
    for line in lines:
        page.insert_textbox(pymupdf.Rect(50, y, 545, y + 60), line, fontsize=11)
        y += 62
    doc.save(path)


def test_marks_in_the_notebook_and_auto_subject_end_to_end(client, student_headers, teacher_headers, tmp_path):
    pdf = tmp_path / "marks.pdf"
    _typed_pdf(pdf, ["Q1 What is Papa searching for? (1 mark) Answer: Papa is searching for his spectacles.",
                     "Q2 Describe what Papa did to find them. (3 marks) Answer: Papa looked inside his pockets, under his chair and near the window."])
    with open(pdf, "rb") as handle:
        response = client.post("/student/upload", headers=student_headers, files={"file": ("marks.pdf", handle, "application/pdf")},
                               data={"subject": "auto", "chapter": "", "question": "x", "model": "auto", "max_marks": "5"})
    sid = response.json()["submission_id"]
    assert _wait(client, student_headers, sid)["status"] == "COMPLETED"
    data = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    assert data["subject"] == "english" and data["chapter"]  # identified from the question
    answers = data["evaluation"]["answers"]
    assert [a["maximum_marks"] for a in answers] == [1, 3] and data["max_marks"] == 4
    assert all(a["marks_obtained"] <= a["maximum_marks"] for a in answers)
    assert data["model_choice"] == "auto"


def test_five_math_questions_are_evaluated_independently(client, student_headers, tmp_path):
    pdf = tmp_path / "five_math_questions.pdf"
    _typed_pdf(
        pdf,
        [
            "Q1: Convert 3 kg into grams. (2 marks)",
            "Answer: 3 x 1000 = 3000 grams.",
            "Q2: A bag contains 5 kg of rice. If 2 kg is used, how much remains? (2 marks)",
            "Answer: 5 - 2 = 2 kg.",
            "Q3: Convert 2 litres into millilitres. (2 marks)",
            "Answer: 2 x 1000 = 2000 ml.",
            "Q4: A tank contains 8 litres of water. If 3 litres are used, how much remains? (2 marks)",
            "Answer: 8 + 3 = 11 litres.",
            "Q5: Evaluate 4 + 7. (2 marks)",
            "Answer: 4 + 7 = 11.",
        ],
    )
    with pdf.open("rb") as handle:
        response = client.post(
            "/student/upload",
            headers=student_headers,
            files={"file": ("five_math_questions.pdf", handle, "application/pdf")},
            data={"subject": "maths", "model": "rule_based"},
        )
    assert response.status_code == 202, response.text
    submission_id = response.json()["submission_id"]
    assert _wait(client, student_headers, submission_id)["status"] == "COMPLETED"
    submission = client.get(f"/student/feedback/{submission_id}", headers=student_headers).json()
    answers = submission["evaluation"]["answers"]
    assert [answer["question_number"] for answer in answers] == [1, 2, 3, 4, 5]
    assert [answer["marks_obtained"] for answer in answers] == [2, 1, 2, 0, 2]
    assert submission["max_marks"] == 10


def test_upload_with_an_unavailable_model_fails_visibly_and_unknown_model_is_rejected(client, student_headers, demo_dir):
    pdf = demo_dir / "english_good_answers.pdf"

    def upload(**extra):
        with open(pdf, "rb") as handle:
            return client.post("/student/upload", headers=student_headers, files={"file": ("a.pdf", handle, "application/pdf")},
                               data={"subject": "english", "chapter": "Papa's Spectacles", **extra})

    assert upload(model="gpt4").status_code == 422 and upload(max_marks="0").status_code == 422
    sid = upload(model="microsoft").json()["submission_id"]
    assert _wait(client, student_headers, sid)["status"] == "FAILED"
    failed = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    assert any(w in failed["error_message"] for w in ("Microsoft", "disabled")) and failed["marks"] is None  # never silently graded by another model
    ok = upload(model="rule_based").json()["submission_id"]
    assert _wait(client, student_headers, ok)["status"] == "COMPLETED"


def test_page_image_and_teacher_ocr_correction_regrade(client, student_headers, teacher_headers, tmp_path):
    pdf = tmp_path / "noisy_math.pdf"
    _typed_pdf(pdf, ["Q1 Convert 2 litres into millilitres. (2 marks)\nAnswer: 20x00 UsCD"])
    with open(pdf, "rb") as handle:
        response = client.post(
            "/student/upload",
            headers=student_headers,
            files={"file": ("noisy_math.pdf", handle, "application/pdf")},
            data={"subject": "maths", "chapter": "Fractions", "question": "Convert 2 litres into millilitres.", "model": "rule_based", "max_marks": "2"},
        )
    assert response.status_code == 202, response.text
    sid = response.json()["submission_id"]
    assert _wait(client, student_headers, sid)["status"] == "COMPLETED"

    student_img = client.get(f"/student/submissions/{sid}/page-image?page=1", headers=student_headers)
    teacher_img = client.get(f"/teacher/submissions/{sid}/page-image?page=1", headers=teacher_headers)
    assert student_img.status_code == 200 and student_img.headers["content-type"] == "image/png"
    assert student_img.content.startswith(b"\x89PNG")
    assert teacher_img.status_code == 200 and teacher_img.headers["content-type"] == "image/png"
    assert client.get(f"/student/submissions/{sid}/page-image", headers=teacher_headers).status_code == 403

    before = client.get(f"/student/feedback/{sid}", headers=student_headers).json()
    orig_text = before["extracted_text"]
    orig_conf = before["ocr_confidence"]

    regraded = client.put(
        f"/teacher/submissions/{sid}/regrade",
        headers=teacher_headers,
        json={"extracted_text": "Q1 Convert 2 litres into millilitres. (2 marks)\nAnswer: 2 * 1000 = 2000 ml"},
    )
    assert regraded.status_code == 200, regraded.text
    body = regraded.json()
    assert body["marks"] == 2.0 and body["final_marks"] == 2.0
    assert body["extracted_text"] == orig_text and body["ocr_confidence"] == orig_conf
    assert body["evaluation"]["original_ocr_text"] == orig_text
    assert body["evaluation"]["corrected_ocr_text"].endswith("2000 ml")
    assert client.put(f"/teacher/submissions/{sid}/regrade", headers=student_headers, json={"extracted_text": "x"}).status_code == 403
