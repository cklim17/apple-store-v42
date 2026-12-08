FROM python:3.12-alpine3.22
WORKDIR /app
RUN apk add --no-cache nginx libpq
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY . .
EXPOSE 8080
CMD ["python", "start.py"]
