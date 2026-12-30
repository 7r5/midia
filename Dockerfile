FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# La voz viaja en la imagen: sin internet también habla. Otra voz (VOZ en .env) se descarga la primera vez.
RUN mkdir /voces && python -m piper_tts.download_voices es_MX-claude-high --download-dir /voces && chmod -R a+rX /voces
COPY midia midia
ENV PYTHONUNBUFFERED=1 DATOS=/datos
VOLUME /datos
HEALTHCHECK --interval=60s --start-period=60s CMD python -c "import os,urllib.request as u;u.urlopen('http://127.0.0.1:'+(os.environ.get('PUERTO') or '8787')+'/salud',timeout=5)"
RUN mkdir -p /datos && chown 1000:1000 /datos
USER 1000:1000
CMD ["python","-m","midia.servidor"]
