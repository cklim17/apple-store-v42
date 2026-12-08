FROM python:3.12-alpine3.22
WORKDIR /app
RUN pip install --no-cache-dir boto3==1.42.0
COPY seed.py .
COPY images images
CMD ["python", "seed.py"]
