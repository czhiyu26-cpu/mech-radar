FROM python:3.11-slim

WORKDIR /app
COPY . /app

ENV HOST=0.0.0.0
ENV PORT=18080
EXPOSE 18080

CMD ["python", "server.py"]
