FROM python:3.12-slim
WORKDIR /app
COPY checkout_replay/lab.py checkout_replay/checkout.json /app/
USER 65534:65534
ENTRYPOINT ["python", "-I", "-B", "/app/lab.py"]
