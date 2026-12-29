FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY midia midia
ENV PYTHONUNBUFFERED=1 DATOS=/datos
VOLUME /datos
HEALTHCHECK --interval=60s --start-period=60s CMD python -c "import os,urllib.request as u;u.urlopen('http://127.0.0.1:'+(os.environ.get('PUERTO') or '8787')+'/salud',timeout=5)"
CMD ["python","-m","midia.servidor"]
