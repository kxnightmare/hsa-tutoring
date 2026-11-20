# app.py is the entry point of the website.
# Flask reads this file, learns which URLs ("routes") exist, and runs the matching function for each request.

# os reads environment variables (settings that live outside the code, like the secret key).
import os

# load_dotenv reads the .env file and puts its values into environment variables.
from dotenv import load_dotenv

# Flask is the web framework. render_template turns a Jinja HTML template into a finished page.
from flask import Flask, render_template

# db is the project's own file, db.py: the one place the website opens the database.
import db

# Read .env now, before anything below tries to use SECRET_KEY.
load_dotenv()

# Create the Flask application. __name__ tells Flask where this file lives,
# so it can find the templates/ and static/ folders next to it.
app = Flask(__name__)

# SECRET_KEY signs the session cookie (used later for login) so a user cannot forge or edit it.
# It is read from the environment instead of typed here, so it never ends up in git.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")

# Safety check: if the key is missing, stop immediately with a clear message
# instead of running an app with insecure, unsigned logins.
if not app.config["SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and fill it in.")

# DATABASE is the path to the SQLite file. By default it is tutoring.db next to this file.
# Reading it from the environment lets tests point the app at a temporary database instead.
app.config["DATABASE"] = os.environ.get(
    "DATABASE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tutoring.db")
)

# Hook db.py into the app: closes the database after each request and adds the "flask init-db" command.
db.init_app(app)


# A "route" connects a URL to a Python function.
# @app.route("/") means: when someone visits the home page, run index().
@app.route("/")
def index():
    # Build templates/index.html (wrapped in layout.html) and send it back to the browser.
    return render_template("index.html")
