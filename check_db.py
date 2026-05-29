from database import SessionLocal
import models

db = SessionLocal()
users = db.query(models.UserDB).all()

for u in users:
    print(f"User: {u.username} | Password: {u.password}")

db.close()