from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import auth, models, schemas
from ..config import TEACHER_INVITE_CODE
from ..database import get_db

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_for(user: models.User) -> dict:
    return {"token": auth.create_access_token({"sub": str(user.id), "role": user.role}), "user": user}


@router.post("/register", response_model=schemas.Token)
def register(user: schemas.UserCreate, db: Session = Depends(get_db)):
    email = user.email.lower().strip()
    if db.query(models.User).filter(models.User.email == email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    if user.role == "teacher" and (user.invite_code or "").strip() != TEACHER_INVITE_CODE:
        raise HTTPException(status_code=403, detail="A valid teacher invite code is required to create a teacher account.")
    new_user = models.User(
        name=user.name.strip(), email=email, hashed_password=auth.get_password_hash(user.password), role=user.role
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return _token_for(new_user)


@router.post("/login", response_model=schemas.Token)
def login(login_req: schemas.LoginRequest, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == login_req.email.lower().strip()).first()
    if not user or not auth.verify_password(login_req.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return _token_for(user)


@router.post("/refresh", response_model=schemas.Token)
def refresh(current_user: dict = Depends(auth.get_current_user), db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.id == int(current_user["sub"])).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return _token_for(user)
