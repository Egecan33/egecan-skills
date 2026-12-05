FROM python:latest
ENV APP_ENV=production \
    DATABASE_PASSWORD=pr0d-Zk81-fLq2-77xa
WORKDIR /srv/app

COPY . .
RUN pip install -r requirements.txt
EXPOSE 8000
USER 10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "app.wsgi:application"]
