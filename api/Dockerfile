FROM python:3.12-slim
WORKDIR /app
# ставим библиотеки для API
RUN pip install --no-cache-dir fastapi==0.115.6 "uvicorn[standard]==0.34.0" mysql-connector-python==9.1.0
COPY main.py .
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
