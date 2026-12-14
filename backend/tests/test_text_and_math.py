from src.arithmetic import check_arithmetic, expected_result, final_number
from src.embeddings import HashingEncoder
from src.plagiarism import PlagiarismDetector
from src.segmenter import QuestionSegmenter
from src.textutils import content_terms, round_half, split_sentences


def test_round_half():
    assert round_half(3.3) == 3.5 and round_half(3.2) == 3.0 and round_half(4.75) == 5.0


def test_content_terms_stems_and_drops_stopwords():
    assert content_terms("The plants are growing") == ["plant", "grow"]


def test_split_sentences():
    parts = split_sentences("Papa lost his spectacles. He looked everywhere for them! Where are they?")
    assert len(parts) == 3


def test_arithmetic_checks():
    checks = check_arithmetic("12 x 3 = 35 and 20 ÷ 4 = 5 and 1,000 - 1 = 999")
    assert [c.correct for c in checks] == [False, True, True]
    assert checks[0].actual == 36


def test_expected_result_only_for_pure_arithmetic_questions():
    assert expected_result("What is 20 / 4?") == 5
    assert expected_result("1. Calculate 12 x 3") == 36
    assert expected_result("Is 1/3 of a chocolate bigger than 1/2 of another chocolate?") is None
    assert final_number("so the answer is 5") == 5


def test_no_code_execution_in_arithmetic():
    assert check_arithmetic("__import__('os').system('x') = 1") == []


def test_segmenter_with_and_without_answer_labels():
    pairs = QuestionSegmenter().segment_questions_answers(
        "Question 1: What is summer? Answer: Summer is hot. Q2: What is winter? Answer: Winter is cold."
    )
    assert [p["q_no"] for p in pairs] == ["1", "2"] and "hot" in pairs[0]["answer"]
    unlabeled = QuestionSegmenter().segment_questions_answers("Q1: Who is Papa? Papa is the father of the family.")
    assert unlabeled[0]["answer"].startswith("Papa is the father")


def test_segmenter_recovers_damaged_ocr_prefixes_and_answers():
    ocr_text = (
        "a.c.r.a sum. Hi.orf2,\n"
        "of that is rape searching for the month\n"
        '" Answer para is searching for his\n'
        "spector #\n"
        "# Why does para need in a spectacles !\n"
        "Cervantes )\n"
        "answer . He needs spectacles to read\n"
        "g3 where did Papa took too his\n"
        "spectacles ! ( remarks ) ... .\n"
        "Answer . He searched in the garden\n"
        "104 where does para finally find\n"
        '" His spectacles ! ( remarked\n'
        "Answer the finds his Spectacles\n"
        "on his head\n"
        "# who tell a Papa Where his spectacles\n"
        "are ? ( 2 marks ) &\n"
        'Answer " " The child tells para that his\n'
        "spectacles are on his head"
    )
    pairs = QuestionSegmenter().segment_questions_answers(ocr_text)
    assert len(pairs) == 5
    assert "searching for the month" in pairs[0]["question"]
    assert "spector" in pairs[0]["answer"]
    assert pairs[1]["question"].startswith("Why does para need")
    assert "He needs spectacles to read" in pairs[1]["answer"]
    assert pairs[2]["question"].startswith("where did Papa")
    assert pairs[3]["question"].startswith("where does para finally find")
    assert pairs[3]["answer"].endswith("on his head")
    assert pairs[4]["question"].startswith("who tell a Papa")
    assert "The child tells para" in pairs[4]["answer"]

    math_ocr = (
        "Student Notebook Answer Sheet\n"
        "Q1 What is 20 ( 43 (2 marks )\n"
        "Answeri 2014 5\n"
        "Q2 . What is 12 x 32 (2 marks )\n"
        "Answeri 12 x3 35"
    )
    math_pairs = QuestionSegmenter().segment_questions_answers(math_ocr)
    assert len(math_pairs) == 2
    assert math_pairs[0]["answer"] == "2014 5"
    assert math_pairs[1]["answer"] == "12 x3 35"

    answer_with_common_words = QuestionSegmenter().segment_questions_answers(
        "Q1: How do dogs use smell?\nAnswer: Dogs use it\nto find food and\nwe explain how they track scents."
    )
    assert len(answer_with_common_words) == 1
    assert "track scents" in answer_with_common_words[0]["answer"]


def test_segmenter_preserves_question_numbers_and_multiline_answers():
    pairs = QuestionSegmenter().segment_questions_answers(
        "Q1: Explain the water cycle.\nAnswer: Water evaporates.\n"
        "It later condenses and falls as rain."
    )
    assert pairs[0]["q_no"] == "1" and pairs[0]["numbered"] is True
    assert pairs[0]["answer"] == "Water evaporates.\nIt later condenses and falls as rain."


def test_incomplete_numbered_answer_sheet_is_not_merged():
    from api.routes.student import _answers_from_text

    gap = "Q1: First question?\nAnswer: First answer.\nQ3: Third question?\nAnswer: Third answer."
    missing_answer = "Q1: First question?\nAnswer: First answer.\nQ2: Second question?"
    assert _answers_from_text(gap, "") == []
    assert _answers_from_text(missing_answer, "") == []


def test_five_question_sheet_keeps_each_question_with_its_multiline_answer():
    from api.routes.student import _answers_from_text

    text = (
        "Q1: First question?\nAnswer: First answer line.\nSecond answer line.\n"
        "Q2: Second question?\nAnswer: Second answer.\n"
        "Q3: Third question?\nAnswer: Third answer.\n"
        "Q4: Fourth question?\nAnswer: Fourth answer.\n"
        "Q5: Fifth question?\nAnswer: Fifth answer."
    )
    pairs = _answers_from_text(text, "")
    assert [pair["question_number"] for pair in pairs] == [1, 2, 3, 4, 5]
    assert pairs[0]["student_answer"] == "First answer line.\nSecond answer line."
    assert [pair["question"] for pair in pairs] == [f"{name} question?" for name in (
        "First", "Second", "Third", "Fourth", "Fifth"
    )]


def test_deterministic_math_regression_cases_reward_method_not_wrong_results():
    from src.arithmetic import assess_math_answer

    cases = [
        ("Convert 3 kg into grams.", "3 × 1000 = 3000 grams.", 5),
        ("A bag contains 5 kg of rice. If 2 kg is used, how much remains?", "5 - 2 = 2 kg.", 0),
        ("Convert 2 litres into millilitres.", "2 × 1000 = 2000 ml.", 5),
        ("A tank contains 8 litres of water. If 3 litres are used, how much remains?", "8 + 3 = 11 litres.", 0),
    ]
    results = [assess_math_answer(question, answer, max_marks=5) for question, answer, _ in cases]
    assert [result.marks for result in results] == [5, 2.5, 5, 0]


def test_plagiarism_needs_semantic_and_lexical_match():
    detector = PlagiarismDetector(HashingEncoder())
    same = "Papa is searching everywhere for his lost spectacles in the house."
    flagged = detector.flag_pairs(
        [
            {"student_name": "A", "answer": same},
            {"student_name": "B", "answer": same},
            {"student_name": "C", "answer": "Clouds sail across the sky above the boats."},
        ]
    )
    assert len(flagged) == 1 and {flagged[0]["student_a"], flagged[0]["student_b"]} == {"A", "B"}
    assert detector.similarity("", same) == 0.0


def test_dotenv_loader_does_not_override_real_env(tmp_path, monkeypatch):
    import os

    import src.paths as paths

    env_file = tmp_path / ".env"
    env_file.write_text('A_NEW_KEY=hello  # comment\nGRADER_BACKEND=llm\n# skipped\nEMPTY=\n', encoding="utf-8")
    monkeypatch.setenv("GRADER_BACKEND", "heuristic")
    monkeypatch.delenv("A_NEW_KEY", raising=False)
    paths._load_dotenv(env_file)
    try:
        assert os.environ["A_NEW_KEY"] == "hello" and os.environ["GRADER_BACKEND"] == "heuristic"
    finally:
        os.environ.pop("A_NEW_KEY", None)


def test_segmenter_subquestions_multipage_empty_skipped_and_duplicate():
    from api.routes.student import _answers_from_text

    # Subquestions Q1(a), Q1(b) + multi-page continuation + varied marks
    sheet = (
        "Q1(a) Why do ants move in a line? (1 mark)\n"
        "Answer: Ants leave a smell on the ground\n"
        "so other ants follow the trail.\n"
        "Q1(b) How do dogs help police? (3 marks)\n"
        "Answer: Dogs use their strong sense of smell to track lost people and things."
    )
    segs = QuestionSegmenter().segment_questions_answers(sheet)
    assert [s["q_no"] for s in segs] == ["1(a)", "1(b)"]
    assert "trail" in segs[0]["answer"] and "track lost people" in segs[1]["answer"]
    items = _answers_from_text(sheet, "", 2.0)
    assert [i["max_marks"] for i in items] == [1.0, 3.0]

    # Empty numbered answer, skipped number, and duplicate number are flagged (not mis-assigned)
    empty_q2 = "Q1: What is X? Answer: Y\nQ2: What is Z? Answer:\nQ3: What is W? Answer: K"
    assert _answers_from_text(empty_q2, "", 2.0) == []
    skipped = "Q1: What is X? Answer: Y\nQ3: What is W? Answer: K"
    assert _answers_from_text(skipped, "", 2.0) == []
    dup = "Q1: What is X? Answer: Y\nQ1: What is Z? Answer: K"
    assert _answers_from_text(dup, "", 2.0) == []


def test_segmenter_recovers_damaged_q_labels_and_punctuation():
    from api.routes.student import _answers_from_text

    ocr_sheet = (
        ". Q L What is Papa searching for ?\n"
        "Answer: Papa is searching everywhere\n"
        "for his lost spectacles ...\n"
        "# why does Papa need his spectacles ?\n"
        "He needs them to read the newspaper\n"
        "and cut vegetables\n"
        ",QB . How did Papa lose his spectacles ? .\n"
        "Answer: He forgot where he kept them\n"
        "while moving around the house\n"
        "g4 . Where does Papa finally find his\n"
        "spectacles.\n"
        "Answer: . His spectacles were right there\n"
        "on top of his head\n"
        "95 What did Papa make for dinner ?\n"
        "Answer: - Trains run on railway tracks ... ."
    )
    items = _answers_from_text(ocr_sheet, "", 2.0)
    assert len(items) == 5
    assert [i["question_number"] for i in items] == [1, 2, 3, 4, 5]
    assert "searching everywhere" in items[0]["student_answer"]
    assert "cut vegetables" in items[1]["student_answer"]
    assert "forgot" in items[2]["student_answer"]
    assert "head" in items[3]["student_answer"]
    assert "Trains" in items[4]["student_answer"]


def test_segmenter_recovers_evs_ocr_labels_and_multiline_answers():
    from api.routes.student import _answers_from_text

    evs_ocr = (
        "of how do animals use their sense ...\n"
        "of smell ? ... and #\n"
        "janauer - Animal S. U.S. e s = e.11. to find food ,\n"
        "( I - recognize friends and sense\n"
        "II # endanger\n"
        "Ilge , Why do ants have in a line !\n"
        "Lanswey : - Ants leave a smell - on the\n"
        "If you ground and other anti-follow it\n"
        "103 How do dogs help humans with their\n"
        "LL ... sense of smell ?\n"
        "I Answer : - Dogs help police catch their views\n"
        "It ... and find lost things .\n"
        "# what happens when you drop something\n"
        "It ... sweet on the ground ?\n"
        "Answer: - Within minutes many acts\n"
        "H. Colbert , around it .\n"
        "# Why does a sleeping dog wake up\n"
        "I . When you walk past ?\n"
        "Answer: - cars run on petrol ."
    )
    items = _answers_from_text(evs_ocr, "", 2.0)
    assert len(items) == 5
    assert [i["question_number"] for i in items] == [1, 2, 3, 4, 5]
    assert "food" in items[0]["student_answer"] and "friends" in items[0]["student_answer"]
    assert "smell" in items[1]["student_answer"] and "If you ground" in items[1]["student_answer"]
    assert "police" in items[2]["student_answer"] and "lost things" in items[2]["student_answer"]
    assert "Within minutes" in items[3]["student_answer"]
    assert "cars run on petrol" in items[4]["student_answer"]


def test_segmenter_recovers_maths_ocr_labels_and_word_problems():
    from api.routes.student import _answers_from_text

    maths_ocr = (
        "# converting a big into grams ...\n"
        "Hansuex , 3x. 100. = 300.0 greens in Europe\n"
        "# A bag contains . 5. kg. of rice - 1/2.2 ...\n"
        "If . K.G. is used , how much remains it\n"
        "Hansuey . = 5 - 2 - 2.1 kg.\n"
        '" 0 3. convert 2 litres into milliliters ?\n'
        "Hanswey : - 2 + 1000 = 200.000ml\n"
        "JOHN A tank contains 8 liters at water\n"
        "If - If a liters are used , how much-remal\n"
        'Lanswer . " 8 t 3 . = 11 liters .\n'
        "of 5 catchrate 2014\n"
        "Anyway ? 2o.1 4 . = 5"
    )
    items = _answers_from_text(maths_ocr, "", 2.0)
    assert len(items) == 5
    assert [i["question_number"] for i in items] == [1, 2, 3, 4, 5]
    assert "300.0" in items[0]["student_answer"]
    assert "5 - 2" in items[1]["student_answer"]
    assert "200.000ml" in items[2]["student_answer"]
    assert "11 liters" in items[3]["student_answer"]
    assert "2o.1 4" in items[4]["student_answer"]


def test_corrected_maths_answer_keys_and_chapter_mapping():
    from src.arithmetic import assess_math_answer

    cases = [
        ("Convert 3 kg into grams.", "3 × 1000 = 3000 grams", 2.0),
        ("A bag contains 5 kg of rice. If 2 kg is used, how much remains?", "5 − 2 = 3 kg", 2.0),
        ("Convert 2 litres into millilitres.", "2 × 1000 = 2000 ml", 2.0),
        ("A tank contains 8 litres of water. If 3 litres are used, how much remains?", "8 − 3 = 5 litres", 2.0),
        ("Calculate 20 ÷ 4.", "5", 2.0),
    ]
    for q, ans, expected in cases:
        res = assess_math_answer(q, ans, 2.0)
        assert res is not None and res.marks == expected, (q, res)

    from src.arithmetic import detect_word_problem
    assert detect_word_problem("Explain 1/4 + 2/4 in a word problem") is None


def test_noisy_fraction_ocr_segments_five_independent_questions():
    from api.routes.student import _answers_from_text

    noisy_ocr = "\n".join([
        "# 1 Added.124. to 2/4 .",
        "Hanswers - 1/4 T. 21 4 = 3. 3.",
        "# 0 2 Substract 1/5-from 4/5.",
        "Hanauer - - U.S. - 1 fs . = 21 5",
        "-flag which is greater : 1/2 or 1/4 ?",
        "Answer: 1/2 is greater than 1/4",
        "Il.94 Add 1/3 + 1/3 .",
        "flanswey : = 1/3 T.1.13.313",
        "logs write the fraction for 3 parts",
        "( out - off- & equal parts .",
        "lanswey . = 518.",
    ])
    items = _answers_from_text(noisy_ocr, "", 2.0)
    assert len(items) == 5
    assert [i["question_number"] for i in items] == [1, 2, 3, 4, 5]
    assert "which is greater" not in items[1]["question"].lower()
    assert "add 1/3" not in items[1]["question"].lower()
    assert "1/2 is greater" in items[2]["student_answer"]
    assert "518" in items[4]["student_answer"]


def test_decimal_arithmetic_lead_in_and_evaluation():
    from src.arithmetic import assess_math_answer, expected_result

    assert expected_result("Calculate 2.5 + 1.5.") == 4.0
    assert expected_result("Calculate 5.8 - 2.3.") == 3.5

    q3 = assess_math_answer("Calculate 2.5 + 1.5.", "2.5 + 1.5 = 4.0.", 2.0)
    assert q3 is not None and q3.marks == 2.0

    q4 = assess_math_answer("Calculate 5.8 - 2.3.", "5.8 - 2.3 = 4.5.", 2.0)
    assert q4 is not None and q4.marks == 0.0

    pv_partial = assess_math_answer("What is the place value of 5 in 3.5?", "5", 2.0)
    assert pv_partial is not None and pv_partial.marks == 1.0
    pv_full = assess_math_answer("What is the place value of 5 in 3.5?", "5 tenths", 2.0)
    assert pv_full is not None and pv_full.marks == 2.0
    wd_full = assess_math_answer("Write seven tenths in decimal form.", "0.7", 2.0)
    assert wd_full is not None and wd_full.marks == 2.0
    cmp_wrong = assess_math_answer("Which is greater: 0.8 or 0.5?", "0.5 is greater.", 2.0)
    assert cmp_wrong is not None and cmp_wrong.marks == 0.0
    dp_full = assess_math_answer("In 4.26, what is the digit in the hundredths place?", "6", 2.0)
    assert dp_full is not None and dp_full.marks == 2.0


def test_noisy_decimal_ocr_segments_five_independent_questions():
    from api.routes.student import _answers_from_text

    noisy_ocr = "\n".join([
        "# what is a decimal number ? ...",
        "Answer: Adecimal number has a TV ,",
        "H. decimal point - Very",
        "1. What is the place value of 5. N.",
        "tanover : 5.000000000000000",
        "IQB. Write seven tenths in decimal . form .",
        "I Answer : 0 - ?",
        "( 94 which is greater ! 0.8 or 0.5. ?",
        "I Answer : 0.5 is greater .",
        "I 95. In 4.26 , What is the digit in the",
        "It hundredths place ?",
        'I.Anquet . " 6',
    ])
    items = _answers_from_text(noisy_ocr, "", 2.0)
    assert len(items) == 5
    assert [i["question_number"] for i in items] == [1, 2, 3, 4, 5]
    assert "write seven tenths" not in items[1]["question"].lower()
    assert "0.5 is greater" in items[3]["student_answer"]
    assert "6" in items[4]["student_answer"]


def test_decimal_points_at_line_start_are_never_question_boundaries():
    from api.routes.student import _answers_from_text
    from src.arithmetic import assess_math_answer

    sheet = "\n".join([
        "Q1. Calculate 1.25 + 1.25. (2 marks)",
        "Answer:",
        "2.50",
        "Q2. Which is greater: 0.75 or 0.50? (2 marks)",
        "Answer:",
        "0.75 is greater than 0.50.",
        "Q3. Calculate 5.25 + 5.25. (2 marks)",
        "Answer:",
        "10.50",
    ])
    items = _answers_from_text(sheet, "", 2.0)
    assert len(items) == 3
    assert [i["question_number"] for i in items] == [1, 2, 3]
    assert "2.50" in items[0]["student_answer"]
    assert "0.75" in items[1]["student_answer"]
    assert "10.50" in items[2]["student_answer"]
    assert assess_math_answer(items[0]["question"], items[0]["student_answer"], 2.0).marks == 2.0
    assert assess_math_answer(items[1]["question"], items[1]["student_answer"], 2.0).marks == 2.0
    assert assess_math_answer(items[2]["question"], items[2]["student_answer"], 2.0).marks == 2.0

    # Genuinely unreadable sheet must still fail segmentation -> REVIEW_REQUIRED
    assert _answers_from_text("... /// ---", "", 2.0) == []


def test_decimal_expanded_form_and_definition_scheme():
    from src.arithmetic import assess_math_answer, decimal_question_scheme

    full = assess_math_answer("Write 3.45 in expanded form.", "3 + 0.4 + 0.05", 2.0)
    assert full is not None and full.marks == 2.0

    partial = assess_math_answer("Write 3.45 in expanded form.", "3 + 0.4", 2.0)
    assert partial is not None and 0 < partial.marks < 2.0

    wrong = assess_math_answer("Write 3.45 in expanded form.", "2 + 4 + 5", 2.0)
    assert wrong is not None and wrong.marks == 0.0

    scheme, _ = decimal_question_scheme("What is a decimal number?", 2.0)
    assert len(scheme) == 1 and "decimal point" in scheme[0]["point"].lower()
