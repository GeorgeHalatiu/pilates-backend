import asyncio
import json
import random
import logging
from datetime import datetime, timedelta
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Depends
from typing import List, Dict
import uuid
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from faker import Faker
from tinydb import TinyDB
import bcrypt
import jwt

import models
import schemas
from database import engine, get_db
import sys

models.Base.metadata.create_all(bind=engine)

logging.getLogger("asyncio").setLevel(logging.CRITICAL)
logger = logging.getLogger("uvicorn.error")

fake = Faker()
generator_task = None
is_generating = False
chat_nosql_db = TinyDB('chat_history.json')
reset_codes: Dict[str, str] = {}
mfa_codes: Dict[str, str] = {}

SECRET_KEY = "pilates_studio_secret_key_123456"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    global is_generating, generator_task
    is_generating = False
    if generator_task:
        generator_task.cancel()


app = FastAPI(title="Pilates Studio API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        for connection in self.active_connections:
            await connection.send_text(message)


manager = ConnectionManager()


class ChatConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

        history = chat_nosql_db.all()
        for msg in history:
            await websocket.send_text(json.dumps(msg))

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message_data: dict):
        chat_nosql_db.insert(message_data)
        msg_str = json.dumps(message_data)
        for connection in self.active_connections:
            await connection.send_text(msg_str)


chat_manager = ChatConnectionManager()


@app.get("/setup-database")
def setup_database(db: Session = Depends(get_db)):
    existing_admin = db.query(models.RoleDB).filter(models.RoleDB.name == "Admin").first()
    if existing_admin:
        return {"message": "Database is already set up!"}

    admin_role = models.RoleDB(id=str(uuid.uuid4()), name="Admin")
    user_role = models.RoleDB(id=str(uuid.uuid4()), name="User")
    db.add(admin_role)
    db.add(user_role)
    db.commit()

    admin_user = models.UserDB(
        id=str(uuid.uuid4()),
        username="admin",
        password=bcrypt.hashpw("password123".encode('utf-8'), bcrypt.gensalt()).decode('utf-8'),
        role_id=admin_role.id
    )
    db.add(admin_user)
    db.commit()

    return {"message": "Success! Roles and Admin user created with hashed password."}


@app.post("/register")
def register_user(user_data: schemas.UserRegister, db: Session = Depends(get_db)):
    clean_username = user_data.username.strip()
    clean_password = user_data.password.strip()

    existing_user = db.query(models.UserDB).filter(models.UserDB.username == clean_username).first()
    if existing_user:
        raise HTTPException(status_code=400, detail="Username already exists")

    user_role = db.query(models.RoleDB).filter(models.RoleDB.name == "User").first()
    if not user_role:
        raise HTTPException(status_code=500, detail="Default role not found")

    new_user = models.UserDB(
        id=str(uuid.uuid4()),
        username=clean_username,
        password=bcrypt.hashpw(clean_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8'),
        role_id=user_role.id
    )
    db.add(new_user)
    db.commit()
    return {"message": "User registered successfully"}


@app.post("/login")
def login(user_data: schemas.UserLogin, db: Session = Depends(get_db)):
    clean_username = user_data.username.strip()
    clean_password = user_data.password.strip()

    user = db.query(models.UserDB).filter(models.UserDB.username == clean_username).first()

    if not user or not bcrypt.checkpw(clean_password.encode('utf-8'), user.password.encode('utf-8')):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    mfa_code = str(random.randint(100000, 999999))
    mfa_codes[clean_username] = mfa_code

    return {"message": "MFA required", "mfa_required": True, "mock_code": mfa_code}


@app.post("/forgot-password")
def forgot_password(data: schemas.ForgotPassword, db: Session = Depends(get_db)):
    clean_username = data.username.strip()
    user = db.query(models.UserDB).filter(models.UserDB.username == clean_username).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    code = str(random.randint(100000, 999999))
    reset_codes[clean_username] = code

    return {"message": "Recovery code generated", "mock_code": code}


@app.post("/verify-mfa")
def verify_mfa(data: schemas.VerifyMFA, db: Session = Depends(get_db)):
    clean_username = data.username.strip()
    clean_code = data.code.strip()

    if clean_username not in mfa_codes or mfa_codes[clean_username] != clean_code:
        raise HTTPException(status_code=401, detail="Invalid or expired MFA code")

    user = db.query(models.UserDB).filter(models.UserDB.username == clean_username).first()
    role = db.query(models.RoleDB).filter(models.RoleDB.id == user.role_id).first()

    expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode = {"sub": user.username, "role": role.name, "user_id": user.id, "exp": expire}
    token = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

    del mfa_codes[clean_username]

    return {
        "message": "Login successful",
        "token": token,
        "username": user.username,
        "role": role.name,
        "user_id": user.id
    }


@app.post("/reset-password")
def reset_password(data: schemas.ResetPassword, db: Session = Depends(get_db)):
    clean_username = data.username.strip()
    clean_password = data.new_password.strip()
    clean_code = data.code.strip()

    if clean_username not in reset_codes or reset_codes[clean_username] != clean_code:
        raise HTTPException(status_code=400, detail="Invalid or expired recovery code")

    user = db.query(models.UserDB).filter(models.UserDB.username == clean_username).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user.password = bcrypt.hashpw(clean_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    db.commit()

    del reset_codes[clean_username]
    return {"message": "Password reset successfully"}


@app.post("/sessions", response_model=schemas.Session, status_code=201)
def create_session(session_data: schemas.SessionCreate, db: Session = Depends(get_db)):
    db_session = models.SessionDB(
        id=str(uuid.uuid4()),
        type=session_data.type,
        instructor=session_data.instructor,
        date=session_data.date,
        time=session_data.time,
        user_id=session_data.user_id
    )
    db.add(db_session)
    db.commit()
    db.refresh(db_session)
    return db_session


@app.put("/sessions/{session_id}", response_model=schemas.Session)
def update_session(session_id: str, session_data: schemas.Session, db: Session = Depends(get_db)):
    db_session = db.query(models.SessionDB).filter(models.SessionDB.id == session_id).first()
    if db_session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    db_session.date = session_data.date
    db_session.time = session_data.time
    db_session.type = session_data.type
    db.commit()
    db.refresh(db_session)
    return db_session


@app.get("/sessions", response_model=List[schemas.Session])
def get_sessions(user_id: str, skip: int = 0, limit: int = 100, session_type: str = None,
                 db: Session = Depends(get_db)):
    query = db.query(models.SessionDB).filter(models.SessionDB.user_id == user_id)

    if session_type:
        query = query.filter(models.SessionDB.type == session_type)

    sessions = query.offset(skip).limit(limit).all()
    return sessions


@app.get("/statistics")
def get_statistics(db: Session = Depends(get_db)):
    total = db.query(models.SessionDB).count()
    mat_count = db.query(models.SessionDB).filter(models.SessionDB.type == "Mat Session").count()
    reformer_count = db.query(models.SessionDB).filter(models.SessionDB.type == "Reformer Session").count()

    return {
        "total_sessions": total,
        "mat_sessions": mat_count,
        "reformer_sessions": reformer_count
    }


@app.get("/sessions/{session_id}", response_model=schemas.Session)
def get_session(session_id: str, db: Session = Depends(get_db)):
    session = db.query(models.SessionDB).filter(models.SessionDB.id == session_id).first()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str, db: Session = Depends(get_db)):
    session = db.query(models.SessionDB).filter(models.SessionDB.id == session_id).first()
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    db.delete(session)
    db.commit()
    return None


@app.delete("/admin/clear")
async def clear_all_sessions(db: Session = Depends(get_db)):
    db.query(models.SessionDB).delete()
    db.commit()
    await manager.broadcast("UPDATE_REQUIRED")
    return {"status": "cleared", "message": "All sessions deleted from Database"}


async def generate_fake_sessions(user_id: str):
    global is_generating

    from database import SessionLocal

    while is_generating:
        db = SessionLocal()
        try:
            db_session = models.SessionDB(
                id=str(uuid.uuid4()),
                type=fake.random_element(elements=("Mat Session", "Reformer Session")),
                instructor=fake.name(),
                date=str(fake.date()),
                time=str(fake.time()),
                user_id=user_id
            )
            db.add(db_session)
            db.commit()
            print(f"--> DB Fake session added: {db_session.instructor}")
            await manager.broadcast("UPDATE_REQUIRED")
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"--> ERROR in generator: {e}")
        finally:
            db.close()

        try:
            await asyncio.sleep(2)
        except asyncio.CancelledError:
            break


@app.post("/admin/start")
async def start_generator(user_id: str):
    global is_generating, generator_task
    if not is_generating:
        is_generating = True
        generator_task = asyncio.create_task(generate_fake_sessions(user_id))
        print("--> Generator STARTED")
    return {"status": "started"}


@app.post("/admin/stop")
async def stop_generator():
    global is_generating, generator_task
    is_generating = False
    if generator_task:
        generator_task.cancel()
        print("--> Generator STOPPED")
    return {"status": "stopped"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        manager.disconnect(websocket)

@app.websocket("/ws/chat")
async def chat_websocket_endpoint(websocket: WebSocket):
    await chat_manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            message_payload = json.loads(data)
            message_payload["timestamp"] = datetime.now().strftime("%H:%M")
            await chat_manager.broadcast(message_payload)
    except WebSocketDisconnect:
        chat_manager.disconnect(websocket)
    except Exception as e:
        chat_manager.disconnect(websocket)