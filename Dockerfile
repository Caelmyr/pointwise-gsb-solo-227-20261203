FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LETTERBENCH_DATA=/data
WORKDIR /opt/letterbench
COPY requirements.lock ./
COPY .wheelhouse ./.wheelhouse
RUN if find .wheelhouse -name '*.whl' | grep -q .; then pip install --no-cache-dir --no-index --find-links=.wheelhouse -r requirements.lock; else pip install --no-cache-dir -r requirements.lock; fi && rm -rf .wheelhouse
COPY letterbench ./letterbench
COPY static ./static
EXPOSE 8080
CMD ["python", "-m", "letterbench.web"]
