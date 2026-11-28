@echo off
set TESTING=1
set CHROME_FLAGS=--no-sandbox

:: Start backend server
cd "C:\Users\ssour\OneDrive\Desktop\ai-chief-of-staff\backend"
call .\.venv\Scripts\activate
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log > NUL 2>&1 &
set BACKEND_PID=%!
echo Backend started PID: %BACKEND_PID%
timeout /t 5 > NUL

:: Start frontend dev server
cd "C:\Users\ssour\OneDrive\Desktop\ai-chief-of-staff\frontend"
npm run dev > NUL 2>&1 &
set FRONTEND_PID=%!
echo Frontend started PID: %FRONTEND_PID%
timeout /t 5 > NUL

:: Wait for servers to be ready
echo Waiting for backend...
for /L %i in (1,1,30) do (
    curl -s http://localhost:8000/docs > NUL 2>&1 && echo Backend ready! && goto:backend_ready || echo Waiting...
    timeout /t 1 > NUL
)
echo Backend not ready, continuing anyway

:backend_ready
echo Waiting for frontend...
for /L %i in (1,1,30) do (
    curl -s http://localhost:3000 > NUL 2>&1 && echo Frontend ready! && goto:frontend_ready || echo Waiting...
    timeout /t 1 > NUL
)
echo Frontend not ready, continuing anyway

:frontend_ready
echo Running playwright tests...
cd "C:\Users\ssour\OneDrive\Desktop\ai-chief-of-staff\frontend"
set PLAYWRIGHT_TEST_PROJECT=chromium
..\node_modules\.bin\playwright test --project=chromium 2>&1
set TEST_RESULT=%ERRORLEVEL%

:: Cleanup
echo Killing backend...
taskkill /f /pid %BACKEND_PID% > NUL 2>&1
echo Killing frontend...
taskkill /f /pid %FRONTEND_PID% > NUL 2>&1

echo.
echo Test result: %TEST_RESULT%
end