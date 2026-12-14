from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: str = "student"
    invite_code: Optional[str] = None  # required to register as a teacher

    @field_validator("role")
    @classmethod
    def valid_role(cls, value: str) -> str:
        value = value.lower().strip()
        if value not in {"student", "teacher"}:
            raise ValueError("role must be 'student' or 'teacher'")
        return value


class UserResponse(BaseModel):
    id: int
    name: str
    email: EmailStr
    role: str

    model_config = {"from_attributes": True}


class Token(BaseModel):
    token: str
    user: UserResponse


class LoginRequest(BaseModel):
    email: str
    password: str


class FeedbackResponse(BaseModel):
    id: int
    criteria: str
    text: str
    score: Optional[float] = None

    model_config = {"from_attributes": True}


class SubmissionResponse(BaseModel):
    id: int
    student_id: int
    student_name: Optional[str] = None
    subject: str
    question: Optional[str] = None
    chapter: Optional[str] = None
    status: str
    marks: Optional[float] = None
    max_marks: Optional[float] = None
    final_marks: Optional[float] = None
    evaluation: Optional[dict] = None
    error_message: Optional[str] = None
    extracted_text: Optional[str] = None
    ocr_confidence: Optional[float] = None
    ocr_method: Optional[str] = None
    teacher_marks: Optional[float] = None
    teacher_comment: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    model_choice: Optional[str] = None
    created_at: datetime
    feedback: list[FeedbackResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class StatusResponse(BaseModel):
    status: str
    error_message: Optional[str] = None


class ReviewRequest(BaseModel):
    marks: float = Field(ge=0)
    comment: str = Field(default="", max_length=2000)

    @field_validator("marks")
    @classmethod
    def half_marks(cls, value: float) -> float:
        if abs(value * 2 - round(value * 2)) > 1e-6:
            raise ValueError("marks must be in steps of 0.5")
        return value


class RegradeRequest(BaseModel):
    extracted_text: str = Field(min_length=1, max_length=12000)
    question: Optional[str] = Field(default=None, max_length=1000)
    chapter: Optional[str] = Field(default=None, max_length=200)
    model: Optional[str] = Field(default=None, max_length=40)


class EvaluationRequest(BaseModel):
    student_answer: str = Field(max_length=6000)
    question: str = Field(min_length=1, max_length=1000)
    subject: str = "auto"  # english | maths | evs | auto (identified from the question)
    chapter: str = ""
    model: str = "auto"  # auto | microsoft | meta | rule_based
    max_marks: float = Field(default=5, gt=0, le=20)
    question_type: Optional[str] = None
    reference_answer: Optional[str] = Field(default=None, max_length=3000)

    @field_validator("max_marks")
    @classmethod
    def half_step_marks(cls, value: float) -> float:
        if abs(value * 2 - round(value * 2)) > 1e-6:
            raise ValueError("max_marks must be in steps of 0.5")
        return value
