import uuid
from database import SessionLocal
import models
import bcrypt

def seed_data():
    db = SessionLocal()

    existing_admin = db.query(models.RoleDB).filter(models.RoleDB.name == "Admin").first()
    if existing_admin:
        print("Database already seeded!")
        db.close()
        return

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

    normal_user = models.UserDB(
        id=str(uuid.uuid4()),
        username="student",
        password=bcrypt.hashpw("password123".encode('utf-8'), bcrypt.gensalt()).decode('utf-8'),
        role_id=user_role.id
    )

    db.add(admin_user)
    db.add(normal_user)
    db.commit()

    print("Successfully seeded Database with Roles and Users (Hashed)!")
    db.close()

if __name__ == "__main__":
    seed_data()