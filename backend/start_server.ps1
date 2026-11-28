cd 'C:\Users\ssour\OneDrive\Desktop\ai-chief-of-staff\backend'
& .\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload