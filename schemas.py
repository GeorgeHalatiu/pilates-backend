from pydantic import BaseModel, constr

class SessionBase(BaseModel):
    type: constr(strip_whitespace=True, min_length=1)
    instructor: constr(strip_whitespace=True, min_length=1)
    date: constr(strip_whitespace=True, min_length=1)
    time: constr(strip_whitespace=True, min_length=1)

class SessionCreate(SessionBase):
    user_id: str

class Session(SessionBase):
    id: str
    user_id: str

    class Config:
        from_attributes = True

class UserLogin(BaseModel):
    username: str
    password: str

class UserRegister(BaseModel):
    fullName: str
    username: str
    password: str

class ForgotPassword(BaseModel):
    username: str

class ResetPassword(BaseModel):
    username: str
    code: str
    new_password: str

class VerifyMFA(BaseModel):
    username: str
    code: str