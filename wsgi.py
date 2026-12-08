import os
from app import create_app

app = create_app()
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

application = app