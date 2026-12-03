import os
env_file = r"C:\Users\ssour\OneDrive\Desktop\ai-chief-of-staff\.env"
print(f".env exists: {os.path.exists(env_file)}")
env_file2 = r"C:\Users\ssour\OneDrive\Desktop\ai-chief-of-staff\backend\.env"
print(f"backend/.env exists: {os.path.exists(env_file2)}")
