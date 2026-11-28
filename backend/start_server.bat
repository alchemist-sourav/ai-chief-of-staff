cd "C:\Users\ssour\OneDrive\Desktop\ai-chief-of-staff\backend"
call .\.venv\Scripts\activate
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log