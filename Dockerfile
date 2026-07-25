1. Use the official Python image as a base

FROM python:3.9-slim

2. Set the working directory inside the container

WORKDIR /app

3. Copy the grocery list (requirements) into the container

COPY requirements.txt .

4. Install the Python dependencies

RUN pip install --no-cache-dir -r requirements.txt

5. Copy all the rest of your files (app.py, index.html, .env) into the container

COPY . .

6. Expose port 8000 so AWS knows where to route web traffic

EXPOSE 8000

7. The command to start your FastAPI server

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]