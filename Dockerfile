FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NOVA_BASE_URL_PATH=nova \
    STREAMLIT_SERVER_BASE_URL_PATH=nova \
    # Specify only the exact Reverse Proxy IP(s); never include broad employee LAN subnets (e.g. 10.0.0.0/8)
    NOVA_TRUSTED_PROXIES=127.0.0.1,::1,172.17.0.1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r /app/requirements.txt

COPY . /app

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=10s --start-period=25s --retries=3 \
    CMD python -c "import os, urllib.request; p = os.environ.get('NOVA_BASE_URL_PATH', 'nova').strip('/'); url = f'http://127.0.0.1:8501/{p}/_stcore/health' if p else 'http://127.0.0.1:8501/_stcore/health'; urllib.request.urlopen(url, timeout=5)"

CMD ["sh", "-c", "streamlit run app.py --server.baseUrlPath=${NOVA_BASE_URL_PATH:-nova} --server.port=8501 --server.address=0.0.0.0 --server.headless=true --server.enableCORS=false --server.enableXsrfProtection=true --server.maxUploadSize=200 --browser.gatherUsageStats=false"]
