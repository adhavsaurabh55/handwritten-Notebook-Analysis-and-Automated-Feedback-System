import re
from typing import List, Dict


class QuestionSegmenter:
    def segment_questions_answers(self, text: str) -> List[Dict[str, str]]:
        normalized = re.sub(r"\s+", " ", text).strip()
        chunks = re.split(r"(?=(?:Q|Question)\s*\d+\s*[:.)-]?)", normalized, flags=re.I)
        qa_pairs = []

        for chunk in chunks:
            chunk = chunk.strip()
            if not chunk:
                continue

            match = re.match(r"(?:(?:Q|Question)\s*(\d+))\s*[:.)-]?\s*(.*)", chunk, re.I)
            if not match:
                continue

            q_no = match.group(1)
            q_body = match.group(2).strip()
            answer_match = re.search(r"\b(?:A|Answer)\s*[:.-]\s*", q_body, re.I)
            if answer_match:
                question_body = q_body[: answer_match.start()].strip(" :-")
                answer_body = q_body[answer_match.end() :].strip()
            elif "?" in q_body and q_body.index("?") < len(q_body) - 1:
                # No "Answer:" label: treat the text after the question mark as the answer.
                cut = q_body.index("?") + 1
                question_body, answer_body = q_body[:cut].strip(), q_body[cut:].strip()
            else:
                question_body = q_body
                answer_body = ""
            if question_body or answer_body:
                qa_pairs.append(
                    {
                        "q_no": q_no,
                        "question": question_body,
                        "answer": answer_body,
                    }
                )

        return qa_pairs
