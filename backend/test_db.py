from database import engine

try:
    with engine.connect() as connection:
        print("✅ PostgreSQL connected successfully!")
except Exception as e:
    print("❌ PostgreSQL connection failed!")
    print(e)