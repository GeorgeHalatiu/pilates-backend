from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_create_session():
    response = client.post(
        "/sessions",
        json={
            "type": "Mat Session",
            "instructor": "Test Instructor",
            "date": "2026-05-01",
            "time": "10:00 AM"
        }
    )
    assert response.status_code == 201
    data = response.json()
    assert data["instructor"] == "Test Instructor"
    assert "id" in data

def test_get_sessions():
    response = client.get("/sessions")
    assert response.status_code == 200
    assert isinstance(response.json(), list)

def test_get_single_session():
    create_response = client.post(
        "/sessions",
        json={
            "type": "Reformer Session",
            "instructor": "Jane Doe",
            "date": "2026-06-01",
            "time": "08:00 AM"
        }
    )
    session_id = create_response.json()["id"]

    response = client.get(f"/sessions/{session_id}")
    assert response.status_code == 200
    assert response.json()["instructor"] == "Jane Doe"

def test_delete_session():
    create_response = client.post(
        "/sessions",
        json={
            "type": "Mat Session",
            "instructor": "Delete Me",
            "date": "2026-07-01",
            "time": "12:00 PM"
        }
    )
    session_id = create_response.json()["id"]

    delete_response = client.delete(f"/sessions/{session_id}")
    assert delete_response.status_code == 204

    get_response = client.get(f"/sessions/{session_id}")
    assert get_response.status_code == 404