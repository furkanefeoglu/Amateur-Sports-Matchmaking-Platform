"""Start the development server:  python run.py  →  http://127.0.0.1:5000

- The web application connects with APP_DATABASE_URL (a role that may only read and change rows,
  created by scripts/setup_db.py). Without it, DATABASE_URL is used and a warning is printed.
- Flask's debug mode (with the interactive debugger) is only on when FLASK_DEBUG=1, and the
  server listens on 127.0.0.1 only. Never set FLASK_DEBUG=1 on a server others can reach.
"""
import os

from dotenv import load_dotenv

from app import create_app

load_dotenv()
app_url = os.environ.get("APP_DATABASE_URL")
if not app_url:
    print("Warning: APP_DATABASE_URL is not set, so the app uses DATABASE_URL (an administrator role). "
          "See README, step 3.")
app = create_app(database_url=app_url)

if __name__ == "__main__":
    app.run(host="127.0.0.1", debug=os.environ.get("FLASK_DEBUG") == "1")
