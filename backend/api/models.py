import json
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from .database import Base


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    role = Column(String)  # 'student' or 'teacher'

    submissions = relationship("Submission", back_populates="student", foreign_keys="Submission.student_id")


class Submission(Base):
    __tablename__ = "submissions"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), index=True)
    pdf_path = Column(String)
    status = Column(String, index=True)  # PROCESSING | COMPLETED | REVIEW_REQUIRED | FAILED
    subject = Column(String)
    chapter = Column(String, nullable=True)
    question = Column(Text, nullable=True)
    extracted_text = Column(Text, nullable=True)
    marks = Column(Float, nullable=True)  # AI-suggested marks
    max_marks = Column(Float, nullable=True)
    evaluation_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    ocr_confidence = Column(Float, nullable=True)
    ocr_method = Column(String, nullable=True)
    teacher_marks = Column(Float, nullable=True)  # teacher's final decision (overrides AI marks)
    teacher_comment = Column(Text, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    reviewed_by = Column(String, nullable=True)
    model_choice = Column(String, nullable=True)  # auto | microsoft | meta | rule_based
    default_max_marks = Column(Float, nullable=True)
    created_at = Column(DateTime, default=_now)

    student = relationship("User", back_populates="submissions")
    feedback = relationship("Feedback", back_populates="submission", cascade="all, delete")

    @property
    def evaluation(self):
        return json.loads(self.evaluation_json) if self.evaluation_json else None

    @property
    def student_name(self):
        return self.student.name if self.student else None

    @property
    def final_marks(self):
        return self.teacher_marks if self.teacher_marks is not None else self.marks


class Feedback(Base):
    __tablename__ = "feedbacks"

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id"))
    criteria = Column(String)
    text = Column(Text)
    score = Column(Float, nullable=True)

    submission = relationship("Submission", back_populates="feedback")
