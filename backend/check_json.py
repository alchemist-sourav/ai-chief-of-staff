import json

# The issue: missing closing brace for "parameters" object
# Current ends with: "required":["recipient","subject","body"]}}  (2 closing braces)
# Should end with: "required":["recipient","subject","body"]}}}  (3 closing braces - for parameters, daily_email, and root)

json_str = '{"daily_email":{"name":"Daily Email","description":"Sends a daily email summary","webhook_path":"b904a3e2-fdc3-4d68-a6c1-9118d1c87fa6","enabled":true,"parameters":{"type":"object","properties":{"recipient":{"type":"string","format":"email","description":"Email recipient address"},"subject":{"type":"string","description":"Email subject line"},"body":{"type":"string","description":"Plain text email body"},"body_html":{"type":"string","description":"Optional HTML email body"},"date":{"type":"string","description":"Date for the summary (today, tomorrow, or YYYY-MM-DD)"},"include_tasks":{"type":"boolean","description":"Include task list"},"include_completed_tasks":{"type":"boolean","description":"Include completed tasks"},"include_pending_tasks":{"type":"boolean","description":"Include pending tasks"},"include_upcoming_deadlines":{"type":"boolean","description":"Include upcoming deadlines"},"include_project_updates":{"type":"boolean","description":"Include project updates"},"include_important_reminders":{"type":"boolean","description":"Include important reminders"}},"required":["recipient","subject","body"]}}}'

print("Length:", len(json_str))

try:
    parsed = json.loads(json_str)
    print("Valid!")
    print(json.dumps(parsed, indent=2))
except json.JSONDecodeError as e:
    print("Error at pos", e.pos, ":", e.msg)
    print("Context:", repr(json_str[max(0,e.pos-10):e.pos+10]))
